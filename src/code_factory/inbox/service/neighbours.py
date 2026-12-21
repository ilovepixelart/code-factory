"""The inbox's sources over the owning modules' services, resolved from the registry per call."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from code_factory.checks.service import CheckService
from code_factory.delivery.models import PullView
from code_factory.delivery.service import DeliveryService
from code_factory.follower.service import QueueService
from code_factory.inbox.models import Item, Sections, TicketRef
from code_factory.inbox.rules import permission_item, start_diagnostic
from code_factory.memory.models import MemoryFilter
from code_factory.memory.service import MemoryService
from code_factory.platform.errors import NotFoundError
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import SPAWN_FAILED_CODE
from code_factory.runs.service import HALTED, PermissionService, RunService
from code_factory.screens.service import ScreensService
from code_factory.sessions.models import SessionState
from code_factory.sessions.service import SessionService
from code_factory.settings.models import ConfigUnjudgedError
from code_factory.settings.service import SettingsService
from code_factory.stages.service import StageService
from code_factory.talk.models import QuestionFilter
from code_factory.talk.service import TalkService
from code_factory.tickets.service import ActivityService, TicketService

STOPPED_WINDOW = timedelta(days=30)
PULL_IDLE_AFTER = timedelta(days=2)
PAGE = 100


def _restart_item(ended: datetime, reason: str, code: int | None, *, held: bool) -> Item | None:
    """Keep one retry action for a failed launch, stopped run or current hold."""
    if code == SPAWN_FAILED_CODE:
        return Item(since=ended.timestamp(), kind="start_failure", reason=start_diagnostic(reason))
    if code is None or not reason or (not held and reason == HALTED):
        return None
    return Item(since=ended.timestamp(), reason=reason)


class InboxSources:
    """Each section's items from the module that owns its facts."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def sections(self) -> Sections:
        """Build the page's items with ticket references shared within this read."""
        return await _InboxRead(self._services).sections(compact=False)

    async def counted_sections(self) -> Sections:
        """Build just the items the badge and the board count."""
        return await _InboxRead(self._services).sections(compact=True)


class _InboxRead:
    def __init__(self, services: Services) -> None:
        self._services = services
        self._refs: dict[str, TicketRef | None] = {}

    async def _ref(self, ticket_id: str) -> TicketRef | None:
        if ticket_id not in self._refs:
            try:
                t = await self._services.get(TicketService).get(ticket_id)
            except NotFoundError:
                self._refs[ticket_id] = None
            else:
                self._refs[ticket_id] = (
                    None
                    if t.archived
                    else TicketRef(repository=t.repository, id=t.id, title=t.title)
                )
        return self._refs[ticket_id]

    async def sections(self, *, compact: bool) -> Sections:
        now = datetime.now(UTC)
        counted = {
            "main": await self._main(),
            "questions": await self._questions(compact=compact),
            "permissions": await self._permissions(now, compact=compact),
            "stopped": await self._stopped(now),
            "sessions": await self._sessions(now),
            "screens": await self._screens(compact=compact),
            **await self._pulls(now),
        }
        if compact:
            return counted
        return counted | {
            "rules": await self._rules(),
            "memory": await self._memory(),
            "reviews": await self._reviews(counted),
            "diagnoses": await self._diagnoses(),
        }

    async def _sessions(self, now: datetime) -> list[Item]:
        views = await self._services.get(SessionService).board_views(now.timestamp())
        return [
            Item(
                since=view.last_event_at,
                session={
                    "session_id": view.session_id,
                    "cwd": view.cwd,
                    "action": view.current_action.model_dump() if view.current_action else None,
                },
            )
            for view in views
            if view.state == SessionState.BLOCKED
        ]

    async def _reviews(self, counted: Sections) -> list[Item]:
        """Review-stage tickets without a more specific PR action, with their recorded wait."""
        covered = {
            item.ticket.id
            for section in ("failing", "idle", "mergeable")
            for item in counted[section]
            if item.ticket is not None
        }
        tickets = await self._services.get(TicketService).list()
        placements = await self._services.get(StageService).assess_tickets(tickets)
        waiting = [t for t in tickets if t.id not in covered and placements[t.id].stage == "review"]
        marks = await self._services.get(ActivityService).latest_marks([t.id for t in waiting])
        items = []
        for ticket in waiting:
            mark = marks.get(ticket.id)
            entered = mark.moved_at if mark and mark.moved_to == "review" else None
            items.append(
                Item(
                    since=entered.timestamp() if entered else None,
                    ticket=TicketRef(
                        repository=ticket.repository, id=ticket.id, title=ticket.title
                    ),
                )
            )
        return items

    async def _main(self) -> list[Item]:
        failing = await self._services.get(CheckService).failing_default_branches()
        return [
            Item(
                since=f.at.timestamp(),
                main={**f.model_dump(mode="json", exclude={"at"}), "health": not f.project_failure},
            )
            for f in failing
        ]

    async def _questions(self, *, compact: bool) -> list[Item]:
        talk = self._services.get(TalkService)
        items: list[Item] = []
        cursor: str | None = None
        while True:
            page = await talk.list(QuestionFilter(status="open"), limit=PAGE, cursor=cursor)
            missing = {q.ticket_id for q in page.items} - self._refs.keys()
            if missing:
                fields = await self._services.get(TicketService).reference_fields(sorted(missing))
                self._refs.update(dict.fromkeys(missing))
                self._refs.update(
                    {
                        key: TicketRef(id=key, repository=repository, title=title)
                        for key, (repository, title) in fields.items()
                    }
                )
            for q in page.items:
                ref = self._refs[q.ticket_id]
                if ref is None:
                    continue
                question = {"text": q.text} if compact else {"id": q.id, **q.shown()}
                items.append(Item(since=q.created_at.timestamp(), ticket=ref, question=question))
            cursor = page.next_cursor
            if cursor is None:
                return items

    async def _permissions(self, now: datetime, *, compact: bool) -> list[Item]:
        permissions = self._services.get(PermissionService)
        tallies = {} if compact else await permissions.answered_counts()
        items = []
        for r in await permissions.pending(now):
            words = permission_item(r.model_dump(), tallies.get(r.kind or ""))
            items.append(
                Item(
                    since=r.requested_at.timestamp(),
                    kind="permission",
                    ticket=await self._ref(r.ticket_key),
                    request={"id": r.id, "tool": r.tool, "summary": r.summary},
                    reason=words["reason"],
                    note=words["note"],
                )
            )
        return items

    async def _screens(self, *, compact: bool) -> list[Item]:
        waiting = await self._services.get(ScreensService).waiting()
        return [
            Item(
                since=shot.at.timestamp(),
                kind="screens",
                ticket=ref,
                reason=shot.tree,
                images=[] if compact else list(shot.images),
            )
            for shot in waiting
            if (ref := await self._ref(shot.ticket)) is not None
        ]

    async def _rules(self) -> list[Item]:
        suggested = await self._services.get(PermissionService).suggested()
        return [Item(kind="rule", reason=kind, count=count) for kind, count in suggested]

    async def _memory(self) -> list[Item]:
        entries = await self._services.get(MemoryService).list(MemoryFilter(status="proposed"))
        keys = ("repository", "id", "kind", "statement", "why", "source", "guard", "scope")
        return [
            Item(
                since=datetime.combine(e.date, datetime.min.time(), UTC).timestamp(),
                memory={k: getattr(e, k) for k in keys},
            )
            for e in entries
        ]

    async def _add_owner_actions(self, items: dict[str, Item], *, held: bool) -> None:
        for ticket, reason in (await self._services.get(QueueService).owner_actions()).items():
            # The last dispatch may predate resume. Do not mask a separate run failure.
            if not held and reason == HALTED:
                continue
            item = items.get(ticket)
            if item is None:
                items[ticket] = Item(reason=reason, ticket=await self._ref(ticket))
                continue
            action = start_diagnostic(reason) if item.kind == "start_failure" else reason
            if item.reason != action:
                item.note, item.reason = item.reason, action

    async def _stopped(self, now: datetime) -> list[Item]:
        runs = self._services.get(RunService)
        latest: dict[str, tuple[datetime, str, int | None]] = {}
        for run in await runs.runs_since(now - STOPPED_WINDOW):
            ended = run.ended_at or run.started_at
            if run.ticket_key not in latest or ended >= latest[run.ticket_key][0]:
                latest[run.ticket_key] = (ended, run.halted, run.exit_code)
        # A start the hold refused says to resume; once agents may start again it is not stopped.
        held = await runs.halted_at() is not None
        items: dict[str, Item] = {}
        for ticket, (ended, reason, code) in latest.items():
            item = _restart_item(ended, reason, code, held=held)
            if item is not None:
                item.ticket = await self._ref(ticket)
                items[ticket] = item
        await self._add_owner_actions(items, held=held)
        if items:
            for ticket in await runs.active_ticket_keys():
                items.pop(ticket, None)
        return [item for item in items.values() if item.ticket is not None]

    async def _waits(self, repository: str) -> bool:
        root = await self._services.get(RepositoryService).get(repository)
        try:
            config = await self._services.get(SettingsService).load(Path(root))
        except ConfigUnjudgedError:
            return True
        return not (config.agents is not None and config.agents.merge_approval is False)

    async def _pulls(self, now: datetime) -> dict[str, list[Item]]:
        failing: list[Item] = []
        mergeable: list[Item] = []
        idle: list[Item] = []
        delivery = self._services.get(DeliveryService)
        pulls = await delivery.open_pulls()
        failures = await self._services.get(CheckService).repair_failures(
            {p.ticket_id: p.head for p in pulls if p.head and p.ci != "failed"}
        )
        for pull in pulls:
            ref = await self._ref(pull.ticket_id)
            if ref is None:
                continue
            if pull.ci == "failed":
                failing.append(self._pull_item(pull, ref, "failing"))
                continue
            if pull.ticket_id in failures:
                failing.append(
                    self._pull_item(
                        pull, ref, "failing", note="Factory checks failed on this commit"
                    )
                )
                continue
            if (merge := await self._merge_item(pull, ref)) is not None:
                mergeable.append(merge)
                continue
            if (since := _idle_since(pull, now)) is not None:
                idle.append(Item(since=since, kind="idle", reason=pull.url, ticket=ref))
        return {"mergeable": mergeable, "failing": failing, "idle": idle}

    async def _merge_item(self, pull: PullView, ref: TicketRef) -> Item | None:
        """The inbox item asking the owner to merge `pull`, when it is green and checked."""
        if not _green(pull):
            return None
        try:
            if not await self._checked(pull):
                return None
            waits = await self._waits(pull.repository)
        except NotFoundError:
            # Delivery retains pull history after the checkout is untracked.
            return None
        if waits:
            return self._pull_item(pull, ref, "merge")
        if note := self._services.get(DeliveryService).owner_hold(pull.ticket_id, pull.head):
            return self._pull_item(pull, ref, "merge", note=note)
        return None

    async def _checked(self, pull: PullView) -> bool:
        """Whether the board's checks passed on the head, as the merge needs when they are set."""
        checks = self._services.get(CheckService)
        if not await checks.configured(pull.repository, pull.ticket_id):
            return True
        return await checks.verdict(pull.repository, pull.ticket_id, pull.head) == "passed"

    @staticmethod
    def _pull_item(pull: PullView, ref: TicketRef, kind: str, *, note: str = "") -> Item:
        size = None
        if pull.additions is not None and pull.deletions is not None:
            size = {
                "additions": pull.additions,
                "deletions": pull.deletions,
                "changed_files": pull.changed_files or 0,
            }
        return Item(
            since=pull.since.timestamp(),
            kind=kind,
            reason=pull.url,
            ticket=ref,
            head=pull.head,
            size=size,
            note=note,
        )

    async def _diagnoses(self) -> list[Item]:
        found = await self._services.get(TicketService).list_diagnoses()
        return [
            Item(
                since=d.at.timestamp(),
                ticket=ref,
                diagnosis={"author": d.author, "text": d.text},
            )
            for d in found
            if (ref := await self._ref(d.ticket_id)) is not None
        ]


def _idle_since(pull: PullView, now: datetime) -> float | None:
    """When the pull last moved, if it is a non-draft one that has waited long enough."""
    if pull.draft or pull.updated_on_host is None:
        return None
    if now - pull.updated_on_host < PULL_IDLE_AFTER:
        return None
    return pull.updated_on_host.timestamp()


def _green(pull: PullView) -> bool:
    return (
        pull.ci in {"passed", "none"}
        and not pull.draft
        and not pull.conflict
        and pull.merge_state in {"", "CLEAN"}
        and bool(pull.shipped_head)
        and pull.head == pull.shipped_head
    )

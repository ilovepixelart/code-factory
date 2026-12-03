"""GitHub issues of tracked repositories coming in as tickets, once each, ever."""

import asyncio
import hashlib
import json

from code_factory.delivery.adapters.github_issues import Issue, issue_page
from code_factory.delivery.adapters.trackers import read_tracker
from code_factory.delivery.models import Tracker, TrackerItem
from code_factory.delivery.ports import NewIssueTicket, Switches
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.rules import intake_description, issue_of, triage
from code_factory.delivery.service.base import Collaborators, delivery_attempt, logger
from code_factory.platform.errors import (
    CodeFactoryError,
    ConflictError,
    DatabaseBusyError,
    DatabaseUnavailableError,
)
from code_factory.platform.text.github import github_web
from code_factory.tickets.models import IntakeLink

CONCURRENT_REPOSITORIES = 4
WRITERS = {"admin", "maintain", "write"}


def _tracker_links(item: TrackerItem) -> list[IntakeLink]:
    edges = [IntakeLink(item.url, "blocked_by", target) for target in item.blocked_by]
    if item.parent:
        edges.append(IntakeLink(item.url, "parent", item.parent))
    return edges


class IntakeMixin(Collaborators):
    """Issue intake."""

    async def poll_intake(self, repository: str | None = None) -> list[str]:
        """Import the open issues the repositories admit; the new ticket ids."""
        slots = asyncio.Semaphore(CONCURRENT_REPOSITORIES)
        if repository is not None:
            return await self._poll_repository(repository, slots)
        names = await self._ports.places.names()
        try:
            async with asyncio.TaskGroup() as group:
                polls = []
                for name in names:
                    poll = group.create_task(
                        self._poll_repository(name, slots), name=f"intake:{name}"
                    )
                    polls.append(poll)
        except* (DatabaseBusyError, DatabaseUnavailableError) as errors:
            raise errors.exceptions[0] from None
        return [ticket for poll in polls for ticket in poll.result()]

    async def _poll_repository(self, name: str, slots: asyncio.Semaphore) -> list[str]:
        async with slots:
            try:
                return await self._intake_one(name)
            except DatabaseBusyError, DatabaseUnavailableError:
                raise
            except CodeFactoryError as error:
                logger.warning("delivery: intake of %s failed: %s", name, error)
                return []

    async def _intake_one(self, repository: str) -> list[str]:
        await self._recover_intake(repository)
        switches = await self._ports.places.switches(repository)
        made: list[str] = []
        if switches.github_issues:
            with delivery_attempt("GitHub issue intake", repository):
                made.extend(await self._github_intake(repository, switches))
        for tracker in switches.trackers:
            try:
                made += await self._tracker_intake(repository, tracker)
            except DatabaseBusyError, DatabaseUnavailableError:
                raise
            except CodeFactoryError as error:
                logger.warning(
                    "delivery: %s intake of %s failed: %s", tracker.kind, repository, error
                )
        if switches.trackers:
            await self._ports.tickets.reconcile_intake_links(repository)
        return made

    async def _recover_intake(self, repository: str) -> None:
        """Recover committed tickets even if the next upstream listing no longer has them."""
        async with self._uow() as session:
            pending = await DeliveryRepository(session).pending_intake(repository)
        for source, tracker in pending.items():
            if (ticket := await self._ports.tickets.source_id(repository, source)) is not None:
                await self._complete_intake(repository, source, tracker, ticket)

    async def _complete_intake(
        self, repository: str, source: str, tracker: str, ticket: str
    ) -> None:
        async with self._uow() as session:
            await DeliveryRepository(session).record_intake(
                repository, source, tracker, ticket, self._clock()
            )

    async def _file_issue(self, issue: NewIssueTicket, tracker: str) -> str | None:
        """Reserve admission, file once, and recover an existing source on a winning race."""
        async with self._uow() as session:
            await DeliveryRepository(session).reserve_intake(
                issue.repository, issue.source, tracker, self._clock()
            )
        try:
            ticket = await self._ports.tickets.create(issue)
        except ConflictError:
            existing = await self._ports.tickets.source_id(issue.repository, issue.source)
            if existing is None:
                raise
            await self._complete_intake(issue.repository, issue.source, tracker, existing)
            return None
        await self._complete_intake(issue.repository, issue.source, tracker, ticket)
        return ticket

    async def _tracker_intake(self, repository: str, tracker: Tracker) -> list[str]:
        scope = [
            repository,
            tracker.model_dump(mode="json", exclude={"key"}),
            tracker.key.get_secret_value(),
        ]
        key = (
            tracker.kind
            + ":"
            + hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
        )
        now = self._clock()
        async with self._uow() as session:
            repo = DeliveryRepository(session)
            if not await repo.claim_poll(key, now):
                return []
            cursor = await repo.issue_cursor(key)
        page = await read_tracker(tracker, cursor)
        listing = page.items
        async with self._uow() as session:
            repo = DeliveryRepository(session)
            sources = await repo.bind_tracker_sources(repository, tracker.kind, listing, now)
            imported = await repo.completed_sources(
                repository, [sources.get(item.url, item.url) for item in listing]
            )
        await self._ports.tickets.remember_intake_links(
            repository,
            [
                IntakeLink(
                    sources.get(edge.source, edge.source),
                    edge.kind,
                    sources.get(edge.target, edge.target),
                )
                for item in listing
                for edge in _tracker_links(item)
            ],
        )
        made: list[str] = []
        for item in listing:
            source = sources.get(item.url, item.url)
            if source in imported:
                continue
            new = NewIssueTicket(
                repository=repository,
                title=item.title,
                description=intake_description(item.url, item.body),
                source=source,
                type=item.kind,
                priority=item.priority,
                labels=item.labels,
                due=item.due,
            )
            if (ticket := await self._file_issue(new, tracker.kind)) is not None:
                made.append(ticket)
            imported.add(source)
        async with self._uow() as session:
            await DeliveryRepository(session).advance_issue_cursor(key, cursor, page.following, now)
        return made

    async def _import_issues(
        self, repository: str, origin: str, issues: list[Issue], imported: set[str]
    ) -> list[str]:
        writers: dict[str, bool] = {}
        made: list[str] = []
        for issue in issues:
            if issue.url in imported or not issue_of(issue.url, origin):
                continue
            author = issue.author.login if issue.author else ""
            if author not in writers:
                writers[author] = await self._writes(repository, author)
            if not writers[author]:
                continue
            if (ticket := await self._import(repository, issue)) is not None:
                made.append(ticket)
            imported.add(issue.url)
        return made

    async def _github_intake(self, repository: str, switches: Switches) -> list[str]:
        origin = github_web((await self._ports.git.remote_url(repository) or "").rstrip("/"))
        if origin is None:
            return []
        label = switches.github_label if switches.github_label_required else ""
        scope = json.dumps([repository, origin, label]).encode()
        key = "github:" + hashlib.sha256(scope).hexdigest()
        now = self._clock()
        async with self._uow() as session:
            repo = DeliveryRepository(session)
            if not await repo.claim_poll(key, now):
                return []
            cursor = await repo.issue_cursor(key)
        page = await issue_page(self._gh, await self._ports.places.root(repository), cursor, label)
        async with self._uow() as session:
            imported = await DeliveryRepository(session).completed_sources(
                repository, [issue.url for issue in page.issues]
            )
        made = await self._import_issues(repository, origin, page.issues, imported)
        async with self._uow() as session:
            await DeliveryRepository(session).advance_issue_cursor(key, cursor, page.following, now)
        return made

    async def _writes(self, repository: str, login: str) -> bool:
        if not login or login.endswith("[bot]") or login.startswith("-"):
            return False
        answer = await self._gh_json(
            repository, ["api", f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission"]
        )
        return isinstance(answer, dict) and answer.get("permission") in WRITERS

    async def _import(self, repository: str, issue: Issue) -> str | None:
        labels = [label.name for label in issue.labels.nodes]
        kind, priority = triage(labels)
        return await self._file_issue(
            NewIssueTicket(
                repository=repository,
                title=issue.title or issue.url,
                description=intake_description(issue.url, issue.body),
                source=issue.url,
                type=kind,
                priority=priority,
            ),
            "github",
        )

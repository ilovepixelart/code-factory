"""Starting a check and answering what is known of the checks of a ticket."""

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from code_factory.checks.models import (
    FIX_CHECK_REQUEST,
    MAIN,
    NO_VERDICT_CODES,
    CheckRecord,
    CheckRun,
    ChecksView,
    Containment,
    RunState,
    Scope,
    StepRun,
    Verdict,
    ViewState,
)
from code_factory.checks.rules import failed_step, log_tail, main_due
from code_factory.checks.service.blueprints import BlueprintMixin
from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
)
from code_factory.tickets.models import Ticket

logger = logging.getLogger(__name__)
NO_BRANCH = "the ticket has no branch"
NO_COMMIT = "the ticket's branch holds no commit"
RECORDS_READ = 50
_STATES = {
    Verdict.PASSED: ViewState.PASSED,
    Verdict.FAILED: ViewState.FAILED,
    Verdict.NO_VERDICT: ViewState.NO_VERDICT,
}


def _row_leads(row: CheckRun, newest_at: datetime | None) -> bool:
    """Whether the run row, not the newest record, tells the state."""
    ended = row.finished_at
    return (
        newest_at is None
        or row.state in {RunState.QUEUED, RunState.RUNNING}
        or (ended is not None and ended >= newest_at)
    )


def _row_state(row: CheckRun) -> ViewState:
    """The state a run row stands for."""
    if row.state is RunState.LOST:
        return ViewState.NO_VERDICT
    return ViewState(row.state.value) if row.verdict is None else _STATES[row.verdict]


def _code(data: Mapping[str, Any]) -> int | None:
    code = data.get("exit_code")
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _record(ticket_id: str, at: datetime, data: Mapping[str, Any]) -> CheckRecord:
    return CheckRecord(
        ticket_id=ticket_id,
        at=at,
        commit=str(data.get("commit", "")),
        exit_code=_code(data),
        tree=str(data.get("tree", "")),
        tree_id=str(data.get("tree_id", "")),
        log=str(data.get("log", "")),
        reason=str(data.get("reason", "")),
    )


class QueryMixin(BlueprintMixin):
    """Start a check; read the newest verdicts, logs and runs."""

    async def _insert(  # noqa: PLR0913  # run identity and admission policy
        self,
        repository: str,
        subject: str,
        commit: str,
        details: tuple[Scope, Containment, str],
        *,
        revision: str = "",
        automatic: bool = False,
    ) -> CheckRun | None:
        scope, contained, by = details
        observed = None
        if automatic and subject == MAIN:
            async with self._db() as store:
                observed = await store.records.main(repository)
            if (
                observed is not None
                and observed.commit != commit
                and await self._deps.git.is_ancestor(repository, commit, observed.commit)
            ):
                return None
        now = self._now()
        values = {
            "repository": repository,
            "subject": subject,
            "scope": scope.value,
            "commit": commit,
            "tree_id": await self._deps.git.tree_id(repository, commit),
            "state": RunState.QUEUED.value,
            "contained": contained.value,
            "owner": self._owner,
            "requested_by": by,
            "config_revision": revision,
            "queued_at": now,
            "beat_at": now,
        }
        async with self._db() as store:
            if subject == MAIN:
                await store.remote.lock_main(repository)
                if await store.remote.main_claimed(repository, self._now()):
                    return None
                if automatic:
                    previous = await store.records.main(repository)
                    if previous != observed:
                        return None
                    if (
                        previous is not None
                        and previous.config_revision == revision
                        and not main_due(previous, commit)
                    ):
                        return None
                    issue = await store.records.health(repository, self._opts.factory_id)
                    if (
                        issue is not None
                        and issue.commit == commit
                        and issue.config_revision == revision
                    ):
                        return None
            return await store.runs.insert(values)

    async def start(
        self,
        ticket_id: str,
        scope: Scope = Scope.REACHED,
        by: str = "board",
        head: str | None = None,
    ) -> int:
        """Queue a run of the checks on the ticket's head (its branch's tip by default).

        The id of the run. A run already queued or running for the ticket is a `ConflictError`:
        the partial unique index decides it, not a read before the write.
        """
        ticket = await self._ticket(ticket_id)
        config = await self._config(ticket.repository)
        config.command(scope)
        if not ticket.branch:
            raise BadRequestError(NO_BRANCH)
        commit = head or (await self._deps.git.branch_state(ticket.repository, ticket.branch)).tip
        if not commit:
            raise BadRequestError(NO_COMMIT)
        row = await self._insert(
            ticket.repository, ticket.id, commit, (scope, config.containment(), by)
        )
        if row is None:
            msg = "checks are already running for this ticket"
            raise ConflictError(msg)
        self._wake.set()
        return row.id

    async def needs_shipped_check(self, repository: str, ticket: str, head: str) -> bool:
        """Whether delivery owes this shipped head a required check."""
        async with self._db() as store:
            last = await store.runs.latest(repository, ticket)
        if last is None or last.state not in {RunState.FINISHED, RunState.LOST}:
            return False
        if last.commit != head:
            return True
        return (
            last.state is RunState.FINISHED
            and last.scope is Scope.FAST
            and last.requested_by == FIX_CHECK_REQUEST
            and last.verdict is Verdict.PASSED
        )

    async def queue_head(
        self, ticket_id: str, head: str, by: str = "board", *, review_fix: bool = False
    ) -> int | None:
        """Queue required checks, or a configured fast check for a review fix first."""
        ticket = await self._ticket(ticket_id)
        config = await self._config(ticket.repository)
        if config.commands[Scope.REACHED] is None:
            return None
        if await self.verdict(ticket.repository, ticket.id, head) != "missing":
            return None
        scope = Scope.REACHED
        if review_fix and config.commands[Scope.FAST] is not None:
            fast_code = await self._fast_exit_code(ticket.id, head)
            if fast_code is None:
                scope, by = Scope.FAST, FIX_CHECK_REQUEST
            elif fast_code != 0:
                return None
        try:
            return await self.start(ticket.id, scope=scope, by=by, head=head)
        except ConflictError:
            return None

    async def _fast_exit_code(self, ticket: str, head: str) -> int | None:
        for record in await self._newest_records(ticket):
            data = record.data
            if (
                data.get("scope") == Scope.FAST
                and data.get("commit") == head
                and data.get("outcome") != "killed"
                and (code := _code(data)) is not None
                and code not in NO_VERDICT_CODES
            ):
                return code
        return None

    async def _newest_records(self, ticket_id: str, limit: int = RECORDS_READ) -> list[Any]:
        page = await self._deps.activity.list_activity(
            ticket_id, kinds=["checks"], limit=limit, newest_first=True
        )
        return page.items

    async def get(self, check_id: int) -> CheckRun:
        """The run `check_id`; `NotFoundError` when there is none."""
        return await self._row(check_id)

    async def first_checks(
        self, tips: Sequence[tuple[str, str, str]]
    ) -> dict[tuple[str, str, str], tuple[float, bool]]:
        """First decisive reached checks for routing, with bounded SQL parameter counts."""
        result = {}
        async with self._db() as store:
            for start in range(0, len(tips), 1000):
                result.update(await store.runs.first_checks(tips[start : start + 1000]))
        return result

    async def recent_runs(self, limit: int = 20, subject: str | None = None) -> list[CheckRun]:
        """The newest runs, optionally of one subject (`CF-n` or `main`)."""
        async with self._db() as store:
            return await store.runs.recent(limit, subject)

    async def read_log(self, log: str) -> str | None:
        """The text of a log a `checks` record names; None for any name that is not one of ours."""
        path = await self._logs.within_any(log)
        return None if path is None else await self._logs.text_of(path)

    async def log_chunk(self, check_id: int, offset: int, size: int = 65536) -> tuple[str, int]:
        """What a run's log holds from `offset`, and the next offset; empty before it exists."""
        row = await self._row(check_id)
        if row.factory_id != self._opts.factory_id:
            return "", offset
        path = await self._logs.within(row.repository, row.subject, row.log_path)
        if path is None:
            return "", offset
        text, _, following = await self._logs.page(path, offset, size)
        return text, following

    async def card_records(self, heads: Mapping[str, str]) -> dict[str, list[CheckRecord]]:
        """At most one verdict-bearing record for each card's requested head."""
        found = await self._deps.activity.latest_checks(heads, NO_VERDICT_CODES)
        return {t: [_record(t, item.at, item.data)] for t, item in found.items()}

    async def repair_failures(self, heads: Mapping[str, str]) -> set[str]:
        """Tickets whose latest attempt on the observed head produced a failed verdict."""
        found = await self._deps.activity.latest_checks(heads, frozenset())
        return {
            ticket
            for ticket, item in found.items()
            if (code := _code(item.data)) is not None
            and code != 0
            and code not in NO_VERDICT_CODES
            and item.data.get("outcome") not in {"killed", "infrastructure"}
        }

    async def records_of(self, ids: Sequence[str]) -> dict[str, list[CheckRecord]]:
        """Each ticket's `checks` records, oldest first, in one read; none: the ticket is absent."""
        found = await self._deps.activity.records_of(list(ids), "checks")
        return {t: [_record(t, item.at, item.data) for item in items] for t, items in found.items()}

    async def records(self, repository: str, ticket_ids: Sequence[str]) -> list[CheckRecord]:
        """Full checks among each known ticket's latest 100 attempts, oldest first."""
        recent = await self._deps.activity.recent_repository_records(
            repository, ticket_ids, "checks", limit=100
        )
        found = [
            _record(ticket, item.at, item.data)
            for ticket in ticket_ids
            for item in recent.get(ticket, ())
            if item.data.get("scope") != Scope.FAST
        ]
        return sorted(found, key=lambda record: record.at)

    async def step_runs(
        self, newest: int | None = None, *, repository: str | None = None
    ) -> list[StepRun]:
        """Recent eligible check steps, optionally scoped to a repository before the limit."""
        return [
            StepRun(
                ticket_id=item.ticket_id,
                at=item.at,
                seconds=dict(item.data.get("seconds") or {}),
                states=dict(item.data.get("steps") or {}),
                retried=list(item.data.get("retried") or []),
                lock_waits=dict(item.data.get("lock_waits") or {}),
                slept=False,
            )
            for item in await self._deps.activity.timed_checks(newest, repository=repository)
        ]

    async def running(self, ids: Sequence[str]) -> set[str]:
        """The tickets among `ids` that have a queued or running check."""
        return set(await self.running_heads(ids))

    async def running_heads(self, ids: Sequence[str]) -> dict[str, str]:
        """The commit of each queued or running ticket check."""
        wanted = set(ids)
        async with self._db() as store:
            active = await store.runs.active()
        return {row.subject: row.commit for row in active if row.subject in wanted}

    async def configured(self, repository: str, ticket_id: str = "") -> bool:
        """A registered ticket still requires checks on peers without a local command."""
        if (await self._config(repository)).commands[Scope.REACHED] is not None:
            return True
        if not ticket_id:
            return False
        async with self._db() as store:
            if await store.spec.registered(ticket_id) or await store.spec.blueprint(ticket_id):
                return True
        config = await self._deps.settings.load(await self._root(repository))
        if config.blueprints is None:
            return False
        try:
            return await self._blueprint(await self._ticket(ticket_id)) is not None
        except ConflictError:
            return True

    async def log_tail(self, ticket_id: str, log: str, lines: int = 40) -> str:
        """The selected attempt's last log lines, restricted to this ticket."""
        ticket = await self._ticket(ticket_id)
        path = await self._logs.within(ticket.repository, ticket.id, log)
        text = None if path is None else await self._logs.text_of(path)
        return "" if text is None else log_tail(text, lines)

    async def latest(
        self, ticket_id: str, log_offset: int = 0, log_chars: int = 4000
    ) -> ChecksView:
        """The newest run of the ticket and a page of its log."""
        ticket = await self._ticket(ticket_id)
        async with self._db() as store:
            row = await store.runs.latest(ticket.repository, ticket.id)
        newest = await self._newest_records(ticket.id, RECORDS_READ)
        view = await self._view(ticket, row, newest)
        if view.state is ViewState.NONE:
            return view
        return await self._paged(ticket, view, log_offset, log_chars)

    async def _view(self, ticket: Ticket, row: CheckRun | None, records: list[Any]) -> ChecksView:
        """The state, commit, code and reasons of the newer of the row and the record."""
        newest = records[0] if records else None
        if row is not None and _row_leads(row, None if newest is None else newest.at):
            commit, code, log = row.commit, row.exit_code, row.log_path
            state = _row_state(row)
            at, check_id = row.finished_at, row.id
        elif newest is not None:
            commit, code, log = (
                str(newest.data.get("commit", "")),
                _code(newest.data),
                str(newest.data.get("log", "")),
            )
            state = self._record_state(code)
            at, check_id = newest.at, None
        else:
            return ChecksView(state=ViewState.NONE)
        record = next((r.data for r in records if r.data.get("commit") == commit), {})
        steps = record.get("steps") or {}
        tip = ""
        if ticket.branch:
            tip = (await self._deps.git.branch_state(ticket.repository, ticket.branch)).tip
        return ChecksView(
            state=state,
            check_id=check_id,
            commit=commit,
            head_current=bool(tip) and tip == commit,
            exit_code=code,
            failed_step=failed_step(list(steps.items())) if isinstance(steps, dict) else "",
            reason=str(record.get("reason", "")),
            finished_at=at,
            log_tail=log,
        )

    def _record_state(self, code: int | None) -> ViewState:
        """The state a recorded exit `code` stands for."""
        if code is None:
            return ViewState.NO_VERDICT
        if code == 0:
            return ViewState.PASSED
        return ViewState.NO_VERDICT if self._deps.stages.no_verdict(code) else ViewState.FAILED

    async def _paged(self, ticket: Ticket, view: ChecksView, offset: int, chars: int) -> ChecksView:
        """`view` with a page of its log: only a log of this ticket right in the logs folder."""
        path = await self._logs.within(ticket.repository, ticket.id, view.log_tail)
        if path is None:
            return view.model_copy(update={"log_tail": "", "log_offset": offset})
        text, size, following = await self._logs.page(path, max(offset, 0), max(chars, 0))
        return view.model_copy(
            update={
                "log_tail": text,
                "log_offset": max(offset, 0),
                "log_size": size,
                "next_offset": following,
            }
        )

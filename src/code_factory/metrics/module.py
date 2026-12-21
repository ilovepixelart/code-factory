"""The `metrics` module as the platform sees it.

The adapters here wrap each owning service in the port this module reads. The runs module is
listed after this one, so its service is asked when a port is read.
"""

from bisect import bisect_left
from collections.abc import Sequence
from datetime import datetime
from itertools import batched
from pathlib import Path

from code_factory.board.service import MergeLedger
from code_factory.checks.service import CheckService
from code_factory.git.service import GitService
from code_factory.metrics import tables  # noqa: F401  # puts the tables on Base.metadata
from code_factory.metrics.adapters import GitReader
from code_factory.metrics.cli import metrics_command
from code_factory.metrics.models import (
    CheckRecord,
    RunFacts,
    StageMove,
    StepRun,
    TicketFlow,
    TrackedRepo,
)
from code_factory.metrics.models.recovery import Cohort, RecoveryFact, RetryTrace
from code_factory.metrics.ports import MetricsPorts
from code_factory.metrics.routes import router
from code_factory.metrics.service import MetricsService
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.module import Module, Resources
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import SPAWN_FAILED_CODE, Run
from code_factory.runs.service import RunService
from code_factory.talk.service import TalkService
from code_factory.tickets.models import ActivityEntry, Column
from code_factory.tickets.service import ActivityService, TicketService


class RepositoriesAdapter:
    """Tracked repositories; the default branch is asked of git only when a pass needs it."""

    def __init__(self, repositories: RepositoryService, git: GitService) -> None:
        self._repositories = repositories
        self._git = git

    async def tracked(self) -> list[TrackedRepo]:
        """Every tracked repository, its checkout and default branch."""
        return [
            TrackedRepo(name=record.name, path=Path(record.path))
            for record in await self._repositories.list()
        ]

    async def default_branch(self, name: str) -> str:
        """The default branch git reports for the repository."""
        return (await self._git.facts(name)).default_branch


class TicketsAdapter:
    """Ticket flow facts. The card's "needs next" sentence is not a ticket field yet: empty."""

    def __init__(self, tickets: TicketService) -> None:
        self._tickets = tickets

    async def branch_ids(self, repository: str, branches: list[str]) -> dict[str, str]:
        """Native tickets associated with these exact branches."""
        return await self._tickets.branch_ids(repository, branches)

    async def flow_facts(
        self,
        repository: str,
        ids: Sequence[str] | None = None,
        stages: Sequence[str] | None = None,
        causes: Sequence[str] | None = None,
    ) -> list[TicketFlow]:
        """The repository's tickets with their moves, renamed into this module's values.

        The ticket service has no filter on a cause yet, so `causes` narrows what it returns here.
        """
        columns = None if stages is None else [Column(s) for s in stages]
        found = await self._tickets.flow_facts(
            repository, None if ids is None else list(ids), columns
        )
        found = [t for t in found if causes is None or set(causes) & set(t.caused_by)]
        return [
            TicketFlow(
                id=t.id,
                title=t.title,
                stage=t.stage.value,
                archived=t.archived,
                branch=t.branch,
                created_at=t.created_at,
                caused_by=list(t.caused_by),
                needs="",
                moves=[StageMove(at=m.at, to=m.to.value) for m in t.moves],
            )
            for t in found
        ]


def _cohort(previous: Run, retry: Run) -> Cohort:
    if previous.factory_id != retry.factory_id:
        return "remote"
    return "same" if previous.agent == retry.agent else "switched"


def _unsuccessful(run: Run) -> bool:
    return run.exit_code != 0 or bool(run.halted) or run.limited_until is not None


def _duration(run: Run) -> float | None:
    if run.ended_at is None or run.ended_at < run.started_at:
        return None
    return (run.ended_at - run.started_at).total_seconds()


def _outcome(run: Run, evidence: set[tuple[str, str]]) -> bool | None:
    if run.settled_at is None:
        return None
    if _unsuccessful(run):
        return False
    if run.stage == "review":
        return ("review_submitted", f"run:{run.id}") in evidence
    if run.stage == "spec" and ("document", f"run:{run.id}") in evidence:
        return True
    return bool(run.commits) and not run.uncommitted


def _finding(run: Run) -> str:
    if run.exit_code == SPAWN_FAILED_CODE:
        return "Agent failed to start"
    if run.halted:
        return "Run halted"
    if run.limited_until is not None:
        return "Agent usage limit reached"
    if run.exit_code != 0:
        return (
            "No exit recorded" if run.exit_code is None else f"Run exited with code {run.exit_code}"
        )
    return _missing_evidence(run)


def _missing_evidence(run: Run) -> str:
    if run.stage == "review":
        return "No review verdict submitted"
    if run.uncommitted:
        return "Changes left uncommitted"
    return "No saved document or commit" if run.stage == "spec" else "No verified commit"


def _trace(previous_id: str, retry: Run, recovered: bool | None, ended: datetime) -> RetryTrace:
    return RetryTrace(
        ticket=retry.ticket_key,
        repository=retry.repository,
        stage=retry.stage,
        previous_run=previous_id,
        run=retry.id,
        started=retry.started_at.timestamp(),
        gap_seconds=(retry.started_at - ended).total_seconds(),
        duration_seconds=_duration(retry),
        exit_code=retry.exit_code,
        finding=_finding(retry) if recovered is False else "",
    )


def _retries(
    entries: dict[str, list[ActivityEntry]],
) -> dict[str, tuple[str, str]]:
    links: dict[str, tuple[str, str]] = {}
    for ticket, events in entries.items():
        for event in events:
            if event.kind != "run.started" or event.by != "board":
                continue
            run, prior = event.data.get("run"), event.data.get("retry_of")
            if isinstance(run, str) and isinstance(prior, str) and run != prior:
                links[run] = (ticket, prior)
    return links


def _valid_link(ticket: str, previous: Run, retry: Run) -> bool:
    return (
        previous.ticket_key == retry.ticket_key == ticket
        and previous.repository == retry.repository
        and previous.stage == retry.stage
        and retry.stage in {"spec", "build", "review"}
    )


def _observations(
    runs: dict[str, Run],
    links: dict[str, tuple[str, str]],
    entries: dict[str, list[ActivityEntry]],
    inputs: dict[str, list[datetime]],
    until: datetime,
) -> list[RecoveryFact]:
    facts = []
    evidence = {}
    for ticket, events in entries.items():
        evidence[ticket] = {(event.kind, event.by) for event in events}
        times = inputs.setdefault(ticket, [])
        times.extend(
            event.at for event in events if event.by == "owner" or event.by.startswith("owner:")
        )
        times.sort()
    for run_id, (ticket, prior) in links.items():
        retry, previous = runs.get(run_id), runs.get(prior)
        if (
            retry is None
            or previous is None
            or previous.ended_at is None
            or previous.ended_at > retry.started_at
            or not _valid_link(ticket, previous, retry)
        ):
            continue
        times = inputs[ticket]
        index = bisect_left(times, retry.started_at)
        recovered = _outcome(retry, evidence[ticket])
        trace = _trace(previous.id, retry, recovered, previous.ended_at)
        facts.append(
            RecoveryFact(
                trace=trace,
                stage=retry.stage,
                cohort=_cohort(previous, retry),
                recovered=recovered,
                unsuccessful_run=_unsuccessful(retry),
                duration_seconds=trace.duration_seconds,
                owner_input=index < len(times) and times[index] <= (retry.ended_at or until),
                tokens=retry.tokens,
                cost=retry.cost,
                estimated=retry.cost_estimated,
            )
        )
    return facts


class RunsAdapter:
    """The runs of the run service, renamed into this module's values."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def since(self, since: datetime) -> list[RunFacts]:
        """Runs started at or after `since`, of every repository."""
        return [
            RunFacts(
                repository=run.repository,
                ticket_id=run.ticket_key,
                stage=run.stage,
                agent=run.agent,
                model=run.model,
                connection=run.connection,
                started_at=run.started_at,
                exit_code=run.exit_code,
                halted=run.halted,
                tokens=run.tokens,
                cost=run.cost,
                cost_estimated=run.cost_estimated,
                commits=run.commits,
            )
            for run in await self._services.get(RunService).runs_since(since)
        ]

    async def recoveries(self, since: datetime, until: datetime) -> list[RecoveryFact]:
        """Fetch only linked runs, including predecessors outside the selected range."""
        entries = await self._services.get(ActivityService).recovery_entries(since, until)
        links = _retries(entries)
        if not links:
            return []
        ids = set(links) | {prior for _, prior in links.values()}
        runs = {}
        for batch in batched(ids, 1000, strict=False):
            found = await self._services.get(RunService).runs_by_ids(batch)
            runs.update((run.id, run) for run in found)
        inputs = await self._services.get(TalkService).owner_inputs(list(entries), since, until)
        return _observations(runs, links, entries, inputs, until)

    async def build_starts(
        self, repository: str, since: datetime, until: datetime
    ) -> dict[str, datetime]:
        """The first Build run start of each ticket inside the window."""
        starts: dict[str, datetime] = {}
        for run in await self._services.get(RunService).build_starts(repository, since, until):
            starts.setdefault(run.ticket_key, run.started_at)
        return starts


class ChecksAdapter:
    """The `checks` records of the check service, renamed into this module's values."""

    def __init__(self, checks: CheckService) -> None:
        self._checks = checks

    async def records(self, repository: str, tickets: Sequence[str]) -> list[CheckRecord]:
        """The check verdicts recorded for these tickets of the repository, oldest first."""
        return [
            CheckRecord(ticket_id=r.ticket_id, commit=r.commit, exit_code=r.exit_code, at=r.at)
            for r in await self._checks.records(repository, tickets)
        ]

    async def step_runs(
        self, newest: int | None, *, repository: str | None = None
    ) -> list[StepRun]:
        """Recent check phase results, optionally scoped to a repository."""
        return [
            StepRun(
                ticket_id=r.ticket_id,
                at=r.at,
                seconds=r.seconds,
                states=r.states,
                retried=r.retried,
                lock_waits=r.lock_waits,
                slept=r.slept,
            )
            for r in await self._checks.step_runs(newest, repository=repository)
        ]


def _provide(services: Services, resources: Resources) -> None:
    ports = MetricsPorts(
        repositories=RepositoriesAdapter(services.get(RepositoryService), services.get(GitService)),
        tickets=TicketsAdapter(services.get(TicketService)),
        runs=RunsAdapter(services),
        checks=ChecksAdapter(services.get(CheckService)),
    )
    metrics = MetricsService(resources.uow, ports, GitReader())
    services.add(MetricsService, metrics)
    services.add(MergeLedger, metrics)


def _background(services: Services, tasks: BackgroundTasks) -> None:
    tasks.start("metrics-refresh", services.get(MetricsService).run_refresh_loop)


module = Module(
    name="metrics",
    provide=_provide,
    commands=(metrics_command,),
    background=_background,
    router=router,
)

"""The metrics service: the module's public API. Each method is one use case."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta

from code_factory.metrics.adapters import GitReader, GitUnavailableError
from code_factory.metrics.models import (
    Autonomy,
    FlowPage,
    Forecast,
    Merge,
    RefreshResult,
    RevertedMerge,
    StageMove,
    StepTime,
    TimesReport,
    TrackedRepo,
    Yield,
)
from code_factory.metrics.models.recovery import RecoveryReport
from code_factory.metrics.ports import MetricsPorts
from code_factory.metrics.repository import MetricsRepository
from code_factory.metrics.rules.merges import parse_merges
from code_factory.metrics.rules.recovery import recovery_report
from code_factory.metrics.rules.stages import DEFAULT_RANGE, range_of
from code_factory.metrics.service import reports
from code_factory.metrics.service.deps import Deps, utc_now
from code_factory.metrics.service.flow import WebAddresses, flow_page
from code_factory.metrics.service.refresh import refresh_repository
from code_factory.platform.db import UnitOfWork

logger = logging.getLogger(__name__)
LOOP_INTERVAL_S = 30.0
PASS_TIMEOUT_S = 120.0


class MetricsService:
    """How work moves: the Flow page, gate step times and the reports built on the ledger."""

    def __init__(  # noqa: PLR0913  # the collaborators, with their limits
        self,
        uow: UnitOfWork,
        ports: MetricsPorts,
        git: GitReader,
        now: Callable[[], datetime] = utc_now,
        *,
        pass_timeout_s: float = PASS_TIMEOUT_S,
        loop_interval_s: float = LOOP_INTERVAL_S,
    ) -> None:
        self._deps = Deps(uow, ports, git, now)
        self._web = WebAddresses()
        self._pass_timeout_s = pass_timeout_s
        self._loop_interval_s = loop_interval_s
        self._retry: dict[tuple[str, str], datetime] = {}

    async def recoveries(self, range_name: str | None = None) -> RecoveryReport:
        """Measure linked retry starts in the requested Flow window."""
        _, seconds = range_of(range_name or "")
        until = self._deps.now()
        rows = await self._deps.ports.runs.recoveries(until - timedelta(seconds=seconds), until)
        return recovery_report(rows)

    async def flow(self, range_name: str | None = None) -> FlowPage:
        """The Flow page for `24h`, `7d` or `30d`; any other text, or none, reads as `7d`."""
        return await flow_page(self._deps, self._web, range_name)

    async def recent_reverts(self, repositories: Sequence[str]) -> list[RevertedMerge]:
        """Reverts in the default Flow window, newest first, without building the dashboard."""
        _, length = range_of(DEFAULT_RANGE)
        async with self._deps.uow() as session:
            merges = await MetricsRepository(session).merges_since(
                self._deps.seconds() - length, repositories, reverted_only=True
            )
        ids: dict[str, set[str]] = {}
        for merge in merges:
            if merge.ticket is not None:
                ids.setdefault(merge.repository, set()).add(merge.ticket)
        titles: dict[tuple[str, str], str] = {}
        for repository, tickets in ids.items():
            facts = await self._deps.ports.tickets.flow_facts(repository, ids=sorted(tickets))
            titles.update({(repository, ticket.id): ticket.title for ticket in facts})
        return [
            RevertedMerge(
                repository=m.repository,
                branch=m.branch,
                ticket=m.ticket,
                title=titles.get((m.repository, m.ticket or ""), ""),
            )
            for m in merges
        ]

    async def pull_autonomy(self, tickets: Sequence[str]) -> dict[tuple[str, str, int], Autonomy]:
        """Commit authorship by repository, ticket and hosted pull number."""
        async with self._deps.uow() as session:
            return await MetricsRepository(session).pull_autonomy(tickets)

    async def landed_commit(self, repository: str, ticket: str) -> str | None:
        """Read the ticket's latest unreverted revision from the merge ledger."""
        async with self._deps.uow() as session:
            return await MetricsRepository(session).landed_commit(repository, ticket)

    async def merged_at(self, tickets: Sequence[str]) -> dict[str, float]:
        """When each ticket's work landed on its default branch, as the Flow page counts it."""
        async with self._deps.uow() as session:
            found = await MetricsRepository(session).first_merged(tickets)
        return {ticket: at.timestamp() for ticket, at in found.items()}

    async def refresh(self, repository: str | None = None) -> list[RefreshResult]:
        """Bring the ledger up to date from git, for one repository or every tracked one.

        A repository whose pass fails is logged and skipped when none is named; a named one raises
        its error. `NotFoundError` for a name that is not tracked.
        """
        return await self._refresh(repository, background=False)

    async def _refresh(self, repository: str | None, *, background: bool) -> list[RefreshResult]:
        repos = await self._deps.repositories(repository)
        now = self._deps.now()
        self._retry = {key: due for key, due in self._retry.items() if due > now}
        results: list[RefreshResult] = []
        for repo in repos:
            key = (repo.name, str(repo.path))
            if background and key in self._retry:
                continue
            if repository is not None:
                results.append(await self._pass(repo))
                self._retry.pop(key, None)
                continue
            try:
                results.append(await self._pass(repo))
                self._retry.pop(key, None)
            except GitUnavailableError:
                self._retry[key] = self._deps.now() + timedelta(minutes=10)
                logger.warning(
                    "Git unavailable for %s. Background refresh will retry in 10 minutes.",
                    repo.name,
                )
            except Exception:
                logger.exception("metrics refresh of %s failed", repo.name)
        return results

    async def _pass(self, repo: TrackedRepo) -> RefreshResult:
        async with asyncio.timeout(self._pass_timeout_s):
            return await refresh_repository(self._deps, repo)

    async def run_refresh_loop(self) -> None:
        """Refresh every repository now and every 30 s; ends only when its task is cancelled."""
        while True:
            try:
                await self._refresh(None, background=True)
            except Exception:
                logger.exception("metrics refresh pass failed")
            await asyncio.sleep(self._loop_interval_s)

    async def step_times(self, last: int | None = None) -> list[StepTime]:
        """Each gate step over the newest `last` runs (all when None); `BadRequestError` below 1."""
        return await reports.step_times(self._deps, last)

    async def times_report(self, last: int = 50, repository: str | None = None) -> TimesReport:
        """Step times, minutes per column and reverts since the oldest of the last `last` runs."""
        return await reports.times_report(self._deps, last, repository)

    async def throughput(self, repository: str | None = None) -> list[int]:
        """Tickets first reaching review in each of the last eight UTC weeks, oldest first."""
        return await reports.weekly_throughput(self._deps, repository)

    async def forecast(
        self, open_tickets: int | None = None, repository: str | None = None
    ) -> Forecast:
        """In how many days the open tickets are done (default: those not yet in review)."""
        return await reports.forecast_open(self._deps, open_tickets, repository)

    async def factory(self, repository: str | None = None) -> list[Yield]:
        """The yield of each agent and model on merged work."""
        return await reports.factory_yields(self._deps, repository)

    @staticmethod
    def reached_done(moves: Sequence[StageMove]) -> datetime | None:
        """When a ticket first reached review or later, from its moves (oldest first)."""
        return reports.reached_done(moves)

    @staticmethod
    def merges_in_log(log: str, since: float = 0.0) -> list[Merge]:
        """The pull requests a `git log --format=%H%x1f%P%x1f%ct%x1f%B%x1e` merged since `since`."""
        return parse_merges(log, since)

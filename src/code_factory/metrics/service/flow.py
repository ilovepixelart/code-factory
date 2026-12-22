"""The Flow page: ledger rows, ticket facts, runs and branch cuts through the pure assembly."""

from pathlib import Path

from code_factory.metrics.models import FlowPage, MergeFact, TrackedRepo
from code_factory.metrics.repository import MetricsRepository
from code_factory.metrics.rules.flow import InFlight, assemble_flow, first_builds
from code_factory.metrics.rules.stages import range_of
from code_factory.metrics.service.deps import DAY, Deps, instant
from code_factory.platform.errors import UnavailableError

COST_LOOKBACK_S = 30 * DAY  # a merged ticket's runs may have started before the window
IN_FLIGHT_STAGES = {"build", "review"}


class WebAddresses:
    """Each repository's hosted web address, asked of git once and kept."""

    def __init__(self) -> None:
        self._known: dict[Path, str | None] = {}

    async def of(self, deps: Deps, repo: TrackedRepo) -> str | None:
        """The address, or None when the repository has no supported hosted origin."""
        if repo.path not in self._known:
            try:
                self._known[repo.path] = await deps.git.origin_web(repo.path)
            except UnavailableError:
                return None
        return self._known[repo.path]


def _related(merges: list[MergeFact]) -> dict[str, list[str]]:
    tickets: dict[str, set[str]] = {}
    for merge in merges:
        if merge.ticket is not None:
            tickets.setdefault(merge.repository, set()).add(merge.ticket)
    return {name: sorted(ids) for name, ids in tickets.items()}


async def flow_page(deps: Deps, web: WebAddresses, range_name: str | None) -> FlowPage:
    """The Flow page for the window `range_name` names (any other text reads as seven days)."""
    now = deps.seconds()
    name, length = range_of(range_name or "")
    since = now - length
    repos = await deps.repositories()
    names = [r.name for r in repos]
    async with deps.uow() as session:
        store = MetricsRepository(session)
        merges = await store.merges_since(since, names)
        cuts = await store.cuts_by_repository(names)
    facts = await deps.ports.tickets.flow_by_repository(
        names, stages=sorted(IN_FLIGHT_STAGES), related=_related(merges)
    )
    tickets = {(name, t.id): t for name in names for t in facts[name]}
    in_flight = [
        InFlight(name, t, cuts[name].get(t.branch))
        for (name, _), t in tickets.items()
        if t.stage in IN_FLIGHT_STAGES and t.branch and not t.archived
    ]
    merged_repos = {m.repository for m in merges}
    addresses = {r.name: await web.of(deps, r) for r in repos if r.name in merged_repos}
    runs = await deps.ports.runs.since(instant(since - COST_LOOKBACK_S))
    return assemble_flow(
        range_name=name,
        now=now,
        merges=merges,
        tickets=tickets,
        runs=runs,
        build_starts=first_builds(runs, names, since, now),
        in_flight=in_flight,
        web=addresses,
    )

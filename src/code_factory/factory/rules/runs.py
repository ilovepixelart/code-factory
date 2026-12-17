"""F11 runs counted by stage, state, source, model and agent."""

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence

from code_factory.factory.models import KeyCount, RunBreakdowns, RunCost, RunFact, StageUsage
from code_factory.factory.rules.cost import BOARD

DEFAULT_KEY = "default"


def _counted(runs: Sequence[RunFact], key: Callable[[RunFact], str]) -> list[KeyCount]:
    """Most runs first, equal counts by key."""
    seen = Counter(key(run) or DEFAULT_KEY for run in runs)
    ordered = sorted(seen.items(), key=lambda item: (-item[1], item[0]))
    return [KeyCount(key=name, runs=count) for name, count in ordered]


def run_breakdowns(runs: Sequence[RunFact], since: float, until: float) -> RunBreakdowns:
    """The runs started in `[since, until)` counted five ways; an empty model reads `default`."""
    inside = [run for run in runs if since <= run.started_at < until]
    return RunBreakdowns(
        total=len(inside),
        by_stage=_counted(inside, lambda r: r.stage),
        by_state=_counted(inside, lambda r: r.state),
        by_source=_counted(inside, lambda r: r.source),
        by_model=_counted(inside, lambda r: r.model),
        by_agent=_counted(inside, lambda r: r.agent),
    )


def stage_usage(
    runs: Sequence[RunFact], costs: Mapping[str, RunCost], since: float, until: float
) -> list[StageUsage]:
    """Rank measured usage. Preserve unknown amounts and exclude measurement jobs."""
    groups: dict[str, list[RunFact]] = defaultdict(list)
    for run in runs:
        if run.source == BOARD and since <= run.started_at < until:
            groups[run.stage].append(run)
    result = []
    for stage, rows in groups.items():
        facts = [costs[r.id] for r in rows if r.id in costs]
        tokens = [c.tokens for c in facts if c.tokens is not None]
        prices = [c.cost for c in facts if c.cost is not None]
        result.append(
            StageUsage(
                stage=stage,
                runs=len(rows),
                tokens=sum(tokens) if tokens else None,
                measured=len(tokens),
                priced=len(prices),
                usd=sum(prices) if prices else None,
                estimated=any(c.estimated and c.cost is not None for c in facts),
                ended=sum(r.state != "running" for r in rows),
                finished=sum(r.state == "finished" for r in rows),
            )
        )
    return sorted(result, key=lambda row: (row.tokens is None, -(row.tokens or 0), row.stage))

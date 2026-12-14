"""Rank eligible agents with comparable stage outcomes in the current UTC day."""

from collections import defaultdict
from collections.abc import Sequence
from math import isfinite

from code_factory.team.models import Ask, TeamAgent, TeamRun
from code_factory.team.models.claims import StagePerformance

MIN_RUNS = 3
DAY = 86400


def _performance(rows: list[TeamRun]) -> StagePerformance:
    wins = sum(r.exit_code == 0 and not r.uncommitted for r in rows)
    costs = [r.cost for r in rows if r.cost is not None and isfinite(r.cost) and r.cost >= 0]
    mean = sum(costs) / len(rows) if len(costs) == len(rows) else None
    return StagePerformance(wins / len(rows), mean)


def history(runs: Sequence[TeamRun], now: float) -> dict[tuple[str, str], StagePerformance]:
    """Index once per plan. Never mix agents from another factory (filtered by the caller)."""
    result: dict[tuple[str, str], list[TeamRun]] = defaultdict(list)
    for run in runs:
        if run.exit_code is None or run.halted or run.limited_until is not None:
            continue
        if now // DAY * DAY <= run.started_at <= now:
            result[run.stage, run.agent].append(run)
    return {key: _performance(rows) for key, rows in result.items() if len(rows) >= MIN_RUNS}


def preferred(free: list[TeamAgent], ask: Ask) -> TeamAgent:
    """Preserve configured order for sparse data, ties and explicit retry routing."""
    if len(free) == 1:
        return free[0]
    index = ask.history if ask.history is not None else history(ask.runs, ask.now)
    if any((ask.stage, a.name) not in index for a in free):
        return free[0]
    priced = all(index[ask.stage, a.name].cost is not None for a in free)
    complex_task = bool(
        ask.retry_agent
        or {"complex", "high-risk", "large"} & {x.strip().lower() for x in ask.labels.split(",")}
    )

    def score(agent: TeamAgent) -> tuple[float, float]:
        sample = index[ask.stage, agent.name]
        rate = sample.rate
        cost = sample.cost if priced and sample.cost is not None else 0.0
        # For routine tasks a cheaper agent may win within the same ten-point band.
        return (-rate if complex_task or not priced else -int(rate * 10), cost)

    return min(free, key=score)

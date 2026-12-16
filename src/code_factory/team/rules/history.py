"""Rank eligible agents with comparable stage outcomes in the current UTC day."""

from collections import defaultdict
from collections.abc import Sequence
from math import isfinite

from code_factory.team.models import Ask, TeamAgent, TeamRun
from code_factory.team.models.claims import StagePerformance

type SampleKey = tuple[str, str, str, str]

MIN_RUNS = 3
DAY = 86400


def _performance(rows: list[TeamRun]) -> StagePerformance:
    wins = sum(r.exit_code == 0 and not r.uncommitted for r in rows)
    costs = [r.cost for r in rows if r.cost is not None and isfinite(r.cost) and r.cost >= 0]
    mean = sum(costs) / len(rows) if len(costs) == len(rows) else None
    return StagePerformance(wins / len(rows), mean)


def history(runs: Sequence[TeamRun], now: float) -> dict[SampleKey, StagePerformance]:
    """Index once per plan. Never mix agents from another factory (filtered by the caller)."""
    result: dict[SampleKey, list[TeamRun]] = defaultdict(list)
    for run in runs:
        if run.exit_code is None or run.halted or run.limited_until is not None:
            continue
        if now // DAY * DAY <= run.started_at <= now:
            for repository in {"", run.repository}:
                for model in {"", run.model.strip().casefold()}:
                    result[run.stage, run.agent, repository, model].append(run)
    return {key: _performance(rows) for key, rows in result.items() if len(rows) >= MIN_RUNS}


def preferred(free: list[TeamAgent], ask: Ask) -> TeamAgent:
    """Preserve configured order for sparse data, ties and explicit retry routing."""
    if len(free) == 1:
        return free[0]
    index = ask.history if ask.history is not None else history(ask.runs, ask.now)
    # Compare everyone on the same repository scope. Never borrow another model's
    # track record after the owner changes the configuration of a named agent.
    for repository in (ask.repository, ""):
        samples = {
            a.name: index[key]
            for a in free
            if (key := (ask.stage, a.name, repository, a.model.strip().casefold())) in index
        }
        if len(samples) == len(free):
            break
    else:
        return free[0]
    priced = all(sample.cost is not None for sample in samples.values())
    complex_task = bool(
        ask.retry_agent
        or {"complex", "high-risk", "large"} & {x.strip().lower() for x in ask.labels.split(",")}
    )

    def score(agent: TeamAgent) -> tuple[float, float]:
        sample = samples[agent.name]
        rate = sample.rate
        cost = sample.cost if priced and sample.cost is not None else 0.0
        # For routine tasks a cheaper agent may win within the same ten-point band.
        return (-rate if complex_task or not priced else -int(rate * 10), cost)

    return min(free, key=score)

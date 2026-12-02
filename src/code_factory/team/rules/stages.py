"""Stage times against the cycle, and what the panel shows of one ticket."""

import math
from collections.abc import Sequence

from code_factory.team.models import (
    Event,
    Median,
    Milestone,
    Peek,
    Stage,
    StageTimes,
    TicketFacts,
)
from code_factory.team.rules.rows import milestones

STAGES: tuple[Stage, ...] = ("first_commit", "pull_request", "gate_pass", "merged")
EVENTS = 5


def median(values: Sequence[float]) -> Median:
    """The nearest-rank median: the value at position `ceil(0.5 * n)` of the sorted values."""
    if not values:
        return Median(median=None, count=0)
    ordered = sorted(values)
    return Median(median=ordered[max(math.ceil(0.5 * len(ordered)), 1) - 1], count=len(ordered))


def stage_times(
    tickets: Sequence[TicketFacts], today: float, since: float
) -> tuple[StageTimes, ...]:
    """Read each ticket's history once for today's and the cycle's stage medians."""
    windows: list[tuple[list[float], list[float]]] = [([], []) for _ in STAGES]
    for ticket in tickets:
        filed, *reached = milestones(ticket)
        if filed is None:
            continue
        for at, (daily, cycle) in zip(reached, windows, strict=True):
            if at is None or at < filed:
                continue
            if at >= today:
                daily.append(at - filed)
            if at >= since:
                cycle.append(at - filed)
    return tuple(
        StageTimes(stage=stage, today=median(daily), cycle=median(cycle))
        for stage, (daily, cycle) in zip(STAGES, windows, strict=True)
    )


def peek(ticket: TicketFacts, stages: Sequence[StageTimes]) -> Peek:
    """A ticket's five milestones, each with the cycle's median, and its last five events."""
    reached = milestones(ticket)
    marks = [Milestone(stage="filed", at=reached[0], cycle=None)]
    marks.extend(
        Milestone(stage=times.stage, at=at, cycle=times.cycle.median)
        for times, at in zip(stages, reached[1:], strict=True)
    )
    events = tuple(Event(at=a.at, words=a.words) for a in reversed(ticket.activities[-EVENTS:]))
    return Peek(kind=ticket.kind, column=ticket.column, milestones=tuple(marks), events=events)

"""Aggregate recorded recoveries without inferring success from a process exit alone."""

from collections.abc import Sequence
from heapq import nlargest
from math import fsum

from code_factory.metrics.models.recovery import RecoveryCounts, RecoveryFact, RecoveryReport
from code_factory.metrics.rules.stats import median, percentile


def _counts(rows: Sequence[RecoveryFact]) -> RecoveryCounts:
    durations = [
        row.duration_seconds
        for row in rows
        if row.recovered is not None
        and row.duration_seconds is not None
        and row.duration_seconds >= 0
    ]
    failed = [row for row in rows if row.recovered is False]
    unsuccessful = sum(row.unsuccessful_run for row in failed)
    return RecoveryCounts(
        median_gap_seconds=median([row.trace.gap_seconds for row in rows if row.trace is not None]),
        timed=len(durations),
        median_seconds=median(durations),
        p95_seconds=percentile(durations, 0.95) if durations else None,
        unsuccessful_runs=unsuccessful,
        missing_evidence=len(failed) - unsuccessful,
        attempts=len(rows),
        pending=sum(row.recovered is None for row in rows),
        recovered=sum(row.recovered is True for row in rows),
        owner_input=sum(row.owner_input for row in rows),
        recovered_without_input=sum(row.recovered is True and not row.owner_input for row in rows),
        tokens=sum(row.tokens for row in rows if row.tokens is not None),
        tokens_missing=sum(row.tokens is None for row in rows),
        cost=round(fsum(row.cost for row in rows if row.cost is not None), 6),
        cost_missing=sum(row.cost is None for row in rows),
        estimated=any(row.estimated and row.cost is not None for row in rows),
    )


def recovery_report(rows: Sequence[RecoveryFact]) -> RecoveryReport:
    """Keep a stable set of rows even when there are no observations."""
    return RecoveryReport(
        total=_counts(rows),
        recent_failures=nlargest(
            10,
            (row.trace for row in rows if row.recovered is False and row.trace is not None),
            key=lambda trace: (trace.started, trace.run),
        ),
        by_agent={
            key: _counts([row for row in rows if row.cohort == key])
            for key in ("same", "switched", "remote")
        },
        by_stage={
            key: _counts([row for row in rows if row.stage == key])
            for key in ("spec", "build", "review")
        },
    )

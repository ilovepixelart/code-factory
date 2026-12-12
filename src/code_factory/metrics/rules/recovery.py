"""Aggregate recorded recoveries without inferring success from a process exit alone."""

from collections.abc import Sequence
from math import fsum

from code_factory.metrics.models.recovery import RecoveryCounts, RecoveryFact, RecoveryReport


def _counts(rows: Sequence[RecoveryFact]) -> RecoveryCounts:
    return RecoveryCounts(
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
        by_agent={
            key: _counts([row for row in rows if row.cohort == key])
            for key in ("same", "switched", "remote")
        },
        by_stage={
            key: _counts([row for row in rows if row.stage == key])
            for key in ("spec", "build", "review")
        },
    )

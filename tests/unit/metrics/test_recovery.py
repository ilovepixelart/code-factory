"""Recorded retry outcomes have a settled denominator and explicit usage gaps."""

from code_factory.metrics.models.recovery import RecoveryFact
from code_factory.metrics.rules.recovery import recovery_report


def test_pending_attempts_and_partial_usage_stay_visible() -> None:
    done = RecoveryFact(
        stage="build",
        cohort="same",
        recovered=True,
        owner_input=False,
        cost=0.12,
        tokens=0,
        estimated=True,
    )
    pending = RecoveryFact(
        stage="review",
        cohort="remote",
        recovered=None,
        owner_input=False,
        cost=None,
        tokens=None,
        estimated=False,
    )
    report = recovery_report([done, pending])
    total = report.total
    assert (total.attempts, total.recovered, total.pending) == (2, 1, 1)
    assert total.recovered_without_input == 1
    assert (total.tokens, total.tokens_missing, total.cost, total.cost_missing) == (0, 1, 0.12, 1)
    assert total.estimated
    assert report.by_agent["remote"].pending == 1
    assert report.by_agent["switched"].attempts == 0
    assert report.by_stage["build"].tokens_missing == 0

"""Recorded retry outcomes have a settled denominator and explicit usage gaps."""

from code_factory.metrics.models.recovery import RecoveryFact, RetryTrace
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


def test_duration_and_outcomes_exclude_pending_and_keep_zero_seconds() -> None:
    retry = RecoveryFact(
        stage="build",
        cohort="same",
        recovered=True,
        owner_input=False,
        tokens=None,
        cost=None,
        estimated=False,
    )
    samples = [retry.model_copy(update={"duration_seconds": float(i)}) for i in range(19)]
    samples.extend(
        [
            retry.model_copy(
                update={"recovered": False, "duration_seconds": 99.0, "unsuccessful_run": True}
            ),
            retry.model_copy(update={"recovered": False, "duration_seconds": -1.0}),
            retry.model_copy(
                update={"recovered": None, "duration_seconds": 900.0, "unsuccessful_run": True}
            ),
            retry,
        ]
    )
    report = recovery_report(samples)
    total = report.total
    assert (total.timed, total.median_seconds, total.p95_seconds) == (20, 9.5, 18)
    assert (total.unsuccessful_runs, total.missing_evidence, total.pending) == (1, 1, 1)
    assert report.by_stage["build"] == report.by_agent["same"] == total
    assert report.by_stage["spec"].median_seconds is None
    assert report.by_stage["spec"].p95_seconds is None


def test_recent_failure_limit_preserves_population_and_orders_ties() -> None:
    rows = [
        RecoveryFact(
            stage="build",
            cohort="same",
            recovered=False,
            owner_input=False,
            tokens=None,
            cost=None,
            estimated=False,
            trace=RetryTrace(
                ticket="CF-1",
                repository="trial",
                stage="build",
                previous_run="previous",
                run=f"{i:02}",
                started=i // 2,
                gap_seconds=i,
                duration_seconds=1,
                exit_code=0,
                finding="No verified commit",
            ),
        )
        for i in range(12)
    ]
    report = recovery_report(rows)
    assert [item.run for item in report.recent_failures] == [f"{i:02}" for i in range(11, 1, -1)]
    assert report.total.attempts == 12
    assert report.total.median_gap_seconds == 5.5

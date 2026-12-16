"""The previous failure can change the repair approach without copying its log."""

from datetime import UTC, datetime

from code_factory.stages.models import Record
from code_factory.stages.rules.logs import read_log
from code_factory.stages.rules.recovery import prior_failure, strategy


def check(head: str, code: int = 1, scope: str = "full", step: str = "test") -> Record:
    return Record(
        kind="checks",
        at=datetime.now(UTC),
        data={
            "commit": head,
            "scope": scope,
            "exit_code": code,
            "steps": {step: "failed"},
            "log": f"{head}.log",
        },
    )


def test_only_the_previous_comparable_failed_head_supplies_context() -> None:
    old, current = check("a"), check("b")
    rows = [old, check("other", scope="fast"), check("b"), current, check("newer")]
    assert prior_failure(rows, current) == "a.log"
    for barrier in (check("a", 0), check("b", 0), check("a", 137), check("a", step="lint")):
        assert prior_failure([old, barrier, current], current) == ""
    assert prior_failure([current], current) == ""


def test_matching_test_names_change_strategy_even_when_line_numbers_change() -> None:
    failure = read_log("FAILED tests/unit.py::test_one - line 22")
    prior = read_log("FAILED tests/unit.py::test_one - private details")
    note = strategy(failure, prior)
    assert "different hypothesis" in note
    assert "private details" not in note
    assert strategy(failure, read_log("FAILED tests/unit.py::test_two")) == ""
    assert strategy(failure, None) == ""
    assert strategy(read_log("failed"), read_log("failed")) == ""


def test_repair_guidance_distinguishes_environment_build_and_flaky_reports() -> None:
    assert "toolchain" in strategy(read_log("error[E0463]: missing crate"), None)
    assert "compiler" in strategy(read_log("error[E0308]: mismatched types"), None)
    assert "flakiness" in strategy(read_log("gate: pytest flaky: intermittent"), None)


def test_infrastructure_failure_breaks_the_sequence_even_with_a_test_exit_code() -> None:
    current = check("b")
    old = check("a")
    for outcome in ("infrastructure", "killed"):
        interrupted = old.model_copy(update={"data": {**old.data, "outcome": outcome}})
        assert prior_failure([interrupted, current], current) == ""

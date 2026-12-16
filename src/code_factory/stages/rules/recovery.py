"""Choose a repair approach from local check evidence, keeping old logs out of prompts."""

from collections.abc import Sequence

from code_factory.stages.models import FixRound, LogReading, Record
from code_factory.stages.rules.checks import exit_code_of, failed_steps
from code_factory.stages.rules.logs import BUILD_ENVIRONMENT, no_verdict

REPEAT_LIMIT = 2


def failed_check(check: Record) -> bool:
    """Match the local repair criteria even when hosted CI triggered the repair."""
    code = exit_code_of(check)
    return (
        code is not None
        and code != 0
        and not no_verdict(code)
        and check.text("outcome") not in {"infrastructure", "killed"}
    )


def _previous(records: Sequence[Record], current: Record) -> Record | None:
    """Only compare the preceding distinct head in this scope, never past a green check."""
    seen = False
    for row in reversed(records):
        if row is current:
            seen = True
            continue
        if not seen or row.kind != "checks" or row.text("scope") != current.text("scope"):
            continue
        if not failed_check(row):
            return None
        if row.text("commit") == current.text("commit"):
            continue
        if not row.text("commit") or set(failed_steps(row)) != set(failed_steps(current)):
            return None
        return row
    return None


def prior_failure(records: Sequence[Record], current: Record) -> str:
    """The previous comparable failure log if available."""
    prior = _previous(records, current)
    return prior.text("log") if prior is not None else ""


def consecutive_logs(
    records: Sequence[Record], current: Record, rounds: Sequence[FixRound]
) -> list[str]:
    """Require the two most recent CI repairs to match consecutive distinct failing heads."""
    if len(rounds) < REPEAT_LIMIT:
        return []
    heads = {current.text("commit")}
    paths = [current.text("log")]
    for attempt in reversed(rounds[-REPEAT_LIMIT:]):
        previous = _previous(records, current)
        if (
            attempt.reason != "ci"
            or not attempt.run_id
            or attempt.head in heads
            or previous is None
            or previous.text("commit") != attempt.head
            or previous.at > attempt.at
            or attempt.at > current.at
        ):
            return []
        heads.add(attempt.head)
        paths.append(previous.text("log"))
        current = previous
    return paths if all(paths) and len(set(paths)) == len(paths) else []


def strategy(current: LogReading, previous: LogReading | None) -> str:
    """Describe the evidence without assuming a common cause from a step name alone."""
    if current.failure_reason == BUILD_ENVIRONMENT:
        return (
            "Check the toolchain and installed dependencies first. If the environment blocks "
            "verification, report the missing prerequisite and avoid speculative code changes."
        )
    if previous and current.failing_tests and previous.failing_tests == current.failing_tests:
        return (
            "The same tests failed on the preceding checked commit. Inspect the intervening "
            "diff and reproduce one failing test in isolation. Test a different hypothesis "
            "before editing, then rerun the affected suite. Do not weaken assertions."
        )
    if current.flaky_steps:
        return (
            "The gate reported flakiness. Reproduce the failure in isolation and check for "
            "timing or shared state before changing production code."
        )
    if current.build_failure:
        return "Resolve the first compiler or collection error before investigating later errors."
    return ""

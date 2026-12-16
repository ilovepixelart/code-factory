"""Choose the check run that supplies the visible state."""

from datetime import datetime

from code_factory.checks.models import CheckRun, RunState, Verdict, ViewState

_STATES = {
    Verdict.PASSED: ViewState.PASSED,
    Verdict.FAILED: ViewState.FAILED,
    Verdict.NO_VERDICT: ViewState.NO_VERDICT,
}


def row_leads(row: CheckRun, newest_at: datetime | None) -> bool:
    """Whether the run row, not the newest record, tells the state."""
    ended = row.finished_at
    return (
        newest_at is None
        or row.state in {RunState.QUEUED, RunState.RUNNING}
        or (ended is not None and ended >= newest_at)
    )


def row_state(row: CheckRun) -> ViewState:
    """The state a run row stands for."""
    if row.state is RunState.LOST:
        return ViewState.NO_VERDICT
    return ViewState(row.state.value) if row.verdict is None else _STATES[row.verdict]

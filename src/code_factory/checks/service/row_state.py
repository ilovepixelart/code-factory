"""Choose the check run that supplies the visible state."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from code_factory.checks.models import CheckRecord, CheckRun, RunState, Verdict, ViewState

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


def record_code(data: Mapping[str, Any]) -> int | None:
    """Return a numeric exit code only for completed commands."""
    code = data.get("exit_code")
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def check_record(ticket_id: str, at: datetime, data: Mapping[str, Any]) -> CheckRecord:
    """Read a ticket check from its recorded activity."""
    return CheckRecord(
        ticket_id=ticket_id,
        at=at,
        commit=str(data.get("commit", "")),
        exit_code=record_code(data),
        tree=str(data.get("tree", "")),
        tree_id=str(data.get("tree_id", "")),
        log=str(data.get("log", "")),
        reason=str(data.get("reason", "")),
    )

"""`SessionService.capture`: a hook event recorded as captured at a stated time."""

from pathlib import Path
from typing import Any

from code_factory.platform.db import UnitOfWork
from code_factory.sessions.service import SessionService
from sessions_harness import Clock

SESSION = "capture-at"
STARTED = 1_800_000_000.0


def _event(name: str, **fields: object) -> dict[str, object]:
    return {"hook_event_name": name, "session_id": SESSION, "cwd": "/work", **fields}


async def test_a_call_lasts_from_its_stated_start_to_its_stated_result(
    uow: UnitOfWork, state_dir: Path, clock: Clock
) -> None:
    sessions = SessionService(uow, state_dir=state_dir, clock=clock)
    call = {"tool_name": "Bash", "tool_input": {"command": "make test"}, "tool_use_id": "c1"}

    await sessions.capture(_event("SessionStart", source="startup"), STARTED)
    await sessions.capture(_event("UserPromptSubmit", prompt="Run the tests"), STARTED + 3.5)
    await sessions.capture(_event("PreToolUse", **call), STARTED + 5.0)
    await sessions.capture(_event("PostToolUse", **call), STARTED + 23.25)
    await sessions.ingest_once(wait=True)

    found: Any = await sessions.timeline(SESSION)
    entries = found["entries"]
    # 23.25 - 5.0: the call ran from its stated start to its stated result.
    assert [(e["at"], e["duration_seconds"]) for e in entries] == [
        (STARTED, None),
        (STARTED + 3.5, None),
        (STARTED + 5.0, 18.25),
    ]

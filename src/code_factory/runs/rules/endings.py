"""How a run that did not finish ended, in the words the Flow page counts its agent's runs by."""

import json
import re

from code_factory.platform.text import masked, masked_summary
from code_factory.runs.models import SPAWN_FAILED_CODE, STOPPED_CODE, Run

_CAP = "stopped at its cap:"
_READ_ENOUGH = "read enough: stopped at "


def ending_words(halted: str, exit_code: int) -> str:
    """The ending from `halted` as the follower words it, else from `exit_code`."""
    if not halted:
        return "stopped, no reason recorded" if exit_code == STOPPED_CODE else f"exit {exit_code}"
    if halted.startswith(_CAP):
        return "token cap" if halted.endswith(" tokens") else "time cap"
    if halted.startswith(_READ_ENOUGH):
        stop = halted.removeprefix(_READ_ENOUGH)
        if stop.endswith("with no change in its worktree"):
            return f"no change after {stop.split(' ')[0]} tool calls"
        return "one call repeated"
    return halted.split(":", maxsplit=1)[0]


def _record(line: str) -> dict[str, object]:
    try:
        event = json.loads(line)
    except ValueError, RecursionError:
        return {}
    return dict(event) if isinstance(event, dict) else {}


def _diagnostic(event: dict[str, object]) -> str:
    """Only explicit Claude and Codex errors, never prompts, tool arguments or normal output."""
    kind = event.get("type")
    message: object = None
    if kind == "turn.failed" and isinstance(error := event.get("error"), dict):
        message = error.get("message")
    elif kind == "error":
        message = event.get("message")
    elif kind == "result" and event.get("is_error") is True:
        message = event.get("result")
    if not isinstance(message, str) or not message.strip():
        return ""
    return masked(message.strip().splitlines()[0][:500])


def _tool_name(event: dict[str, object]) -> str:
    item = event.get("item")
    if isinstance(item, dict) and item.get("type") == "mcp_tool_call":
        name = item.get("tool")
        if isinstance(name, str) and re.fullmatch(r"[\w.-]{1,100}", name):
            return name
    return ""


def failure_context(log: str, exit_code: int) -> str:
    """Summarize the launch refusal or observations from the redacted log tail."""
    if exit_code == SPAWN_FAILED_CODE:
        return masked_summary(log) or "The agent could not start."
    tool = error = ""
    for line in log.split("\n"):
        if line.startswith(
            (
                "failed printing to stdout:",
                "ERROR:",
                "Error:",
                "error:",
                "agent launch failed (",
                "claude: not found",
                "codex: not found",
            )
        ):
            error = masked(line[:500])
        elif line.startswith("{"):
            event = _record(line)
            tool = _tool_name(event) or tool
            error = _diagnostic(event) or error
    parts = [f"Agent exited with code {exit_code}."]
    if tool:
        parts.append(f"Last recorded MCP tool: {tool}.")
    if error:
        parts.append(error)
    return " ".join(parts)


def ended_event(run: Run, *, stopped: bool) -> dict[str, object]:
    """The execution facts recorded for any settled run."""
    return {
        "run": run.id,
        "stage": run.stage,
        "exit_code": run.exit_code,
        "commits": run.commits,
        "uncommitted": run.uncommitted,
        "stopped": stopped,
        "tokens": run.tokens,
        "duration_s": None
        if run.ended_at is None
        else (run.ended_at - run.started_at).total_seconds(),
    }

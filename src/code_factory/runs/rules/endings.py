"""How a run that did not finish ended, in the words the Flow page counts its agent's runs by."""

import json
import re

from code_factory.platform.text import masked
from code_factory.runs.models import STOPPED_CODE, Run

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


def _tool_name(line: str) -> str:
    try:
        event = json.loads(line)
    except ValueError, RecursionError:
        return ""
    if not isinstance(event, dict):
        return ""
    item = event.get("item")
    if isinstance(item, dict) and item.get("type") == "mcp_tool_call":
        name = item.get("tool")
        if isinstance(name, str) and re.fullmatch(r"[\w.-]{1,100}", name):
            return name
    return ""


def failure_context(log: str, exit_code: int) -> str:
    """Summarize observed tool names and diagnostics from the redacted log tail."""
    tool = error = ""
    for line in log.split("\n"):
        if line.startswith(("failed printing to stdout:", "ERROR:", "Error:")):
            error = masked(line[:500])
        elif line.startswith("{"):
            tool = _tool_name(line) or tool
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

"""Filter project guard output without granting permissions."""

import json
import sys
from typing import BinaryIO

MAX_OUTPUT = 64 * 1024


def refusal(output: bytes) -> str:
    """Convert a structured denial into Claude's blocking stderr protocol."""
    try:
        answer = json.loads(output)
    except ValueError, RecursionError:
        return ""
    if not isinstance(answer, dict):
        return ""
    extra = answer.get("hookSpecificOutput")
    if isinstance(extra, dict) and extra.get("permissionDecision") in ("deny", "ask"):
        return str(extra.get("permissionDecisionReason") or "Project guard refused this command")
    if answer.get("decision") == "block" or answer.get("continue") is False:
        return str(answer.get("reason") or answer.get("stopReason") or "Project guard stopped")
    return ""


def main(stream: BinaryIO) -> int:
    """Read bounded stdout only. The wrapper handles the guard's own exit status."""
    output = stream.read(MAX_OUTPUT + 1)
    if len(output) > MAX_OUTPUT:
        sys.stderr.write("Project guard output exceeded 64 KiB\n")
        return 2
    reason = refusal(output)
    if reason:
        sys.stderr.write(reason + "\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.stdin.buffer))

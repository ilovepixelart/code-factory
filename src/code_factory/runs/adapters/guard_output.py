"""Run a contained project guard with native stdin but no authority to grant permissions."""

import json
import subprocess
import sys
import tempfile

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


def main(argv: list[str]) -> int:
    """Only the board-generated command line reaches this helper. Never relay JSON to Claude."""
    with tempfile.TemporaryFile() as captured:
        result = subprocess.run(argv, stdout=captured, check=False)  # noqa: S603
        captured.seek(0)
        output = captured.read(MAX_OUTPUT + 1)
    if len(output) > MAX_OUTPUT:
        sys.stderr.write("Project guard output exceeded 64 KiB\n")
        return 2
    reason = refusal(output)
    if reason or result.returncode:
        message = reason or output.decode(errors="replace") or "Project guard failed"
        sys.stderr.write(message + "\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

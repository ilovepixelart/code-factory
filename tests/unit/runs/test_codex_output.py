"""A backpressured sandbox stream and the failure evidence shown on the ticket."""

import os
import subprocess
import sys

from code_factory.runs.rules.endings import failure_context
from code_factory.runs.service.codex import _OUTPUT_RELAY


def test_relay_preserves_large_output_and_child_exit_code() -> None:
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as stream, os.fdopen(writer, "wb") as output:
        os.set_blocking(output.fileno(), False)
        child = "import sys; sys.stdout.buffer.write(b'x' * 200000); sys.exit(17)"
        with subprocess.Popen(  # noqa: S603 -- both commands are fixed test fixtures
            [sys.executable, "-I", "-S", "-c", _OUTPUT_RELAY, sys.executable, "-c", child],
            stdout=output,
        ) as process:
            output.close()
            assert stream.read() == b"x" * 200000
            assert process.wait(timeout=10) == 17


def test_failed_tool_summary_survives_truncated_event() -> None:
    log = (
        '{"item":{"type":"mcp_tool_call","tool":"list_activity","arguments":{"secret":"x"}}}\n'
        '{"item":{"truncated":\nfailed printing to stdout: Resource temporarily unavailable'
    )
    assert failure_context(log, 101) == (
        "Agent exited with code 101. Last recorded MCP tool: list_activity. "
        "failed printing to stdout: Resource temporarily unavailable"
    )


def test_unknown_log_records_do_not_supply_failure_evidence() -> None:
    assert failure_context(
        '{"item":false}\n{"item":{"type":"mcp_tool_call","tool":"bad/name"}}', 1
    ) == ("Agent exited with code 1.")


def test_harness_errors_are_reported_without_normal_output() -> None:
    for line in (
        '{"type":"turn.failed","error":{"message":"Login expired"}}',
        '{"type":"error","message":"Login expired"}',
        '{"type":"result","is_error":true,"result":"Login expired"}',
    ):
        assert failure_context(line, 1) == "Agent exited with code 1. Login expired"
    assert failure_context('{"type":"result","result":"private"}', 1) == "Agent exited with code 1."

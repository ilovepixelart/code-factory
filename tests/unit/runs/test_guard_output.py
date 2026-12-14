"""A hook may deny a command, but cannot approve or rewrite one."""

import sys

import pytest

from code_factory.runs.adapters.guard_output import main, refusal


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            (
                b'{"hookSpecificOutput":{"permissionDecision":"deny",'
                b'"permissionDecisionReason":"UI text"}}'
            ),
            "UI text",
        ),
        (b'{"decision":"block","reason":"Not ready"}', "Not ready"),
        (b'{"continue":false,"stopReason":"Wait"}', "Wait"),
        (b'{"hookSpecificOutput":{"permissionDecision":"allow"}}', ""),
        (b"[]", ""),
        (b"OK", ""),
    ],
)
def test_native_guard_results(body: bytes, expected: str) -> None:
    assert refusal(body) == expected


@pytest.mark.parametrize(
    ("command", "code"),
    [
        ("print('x' * 70000)", 2),
        ("raise SystemExit(1)", 2),
        ("""print('{"decision":"block"}')""", 2),
        ("""print('{"decision":"approve"}')""", 0),
    ],
)
def test_no_project_json_reaches_claude(
    command: str, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([sys.executable, "-c", command]) == code
    streams = capsys.readouterr()
    assert not streams.out
    assert bool(streams.err) == (code != 0)

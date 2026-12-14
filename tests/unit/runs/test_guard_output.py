"""A hook may deny a command, but cannot approve or rewrite one."""

from io import BytesIO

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
    ("output", "code"),
    [
        (b"x" * 70000, 2),
        (b"", 0),
        (b'{"decision":"block"}', 2),
        (b'{"decision":"approve"}', 0),
    ],
)
def test_no_project_json_reaches_claude(
    output: bytes, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(BytesIO(output)) == code
    streams = capsys.readouterr()
    assert not streams.out
    assert bool(streams.err) == (code != 0)

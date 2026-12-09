"""A demo session's hook events and when each was captured.

The gaps are the ones measured on real agent runs (`DEMO_TIMINGS`); the expected times below are
those gaps added up by hand, counted back from the moment the session ends.
"""

from pathlib import Path

import pytest

from code_factory.sample.models.demo import DemoSession
from code_factory.sample.rules import session_events

CWD = Path("/work/shop")
SESSION = DemoSession(
    session_id="s1",
    ticket="A ticket",
    prompt="Do it",
    tools=(("Read", "a.py"), ("Edit", "a.py"), ("Bash", "make test")),
    messages=(),
)


def _times(session: DemoSession, end: float) -> list[tuple[str, object]]:
    events = session_events(session, CWD, end)
    return [(str(payload["hook_event_name"]), pytest.approx(at)) for payload, at in events]


def test_an_ended_session_ends_at_the_stated_time_with_the_measured_gaps_before_it() -> None:
    # start 0, prompt 3.44, read 2.02 later for 0.90, edit 3.23 later for 0.33, bash 0.60 later
    # for 2.24, stop 2.59 later, end 4.49 later: 19.84 seconds in all.
    start = 1000.0 - 19.84
    assert _times(SESSION, 1000.0) == [
        ("SessionStart", start),
        ("UserPromptSubmit", start + 3.44),
        ("PreToolUse", start + 5.46),
        ("PostToolUse", start + 6.36),
        ("PreToolUse", start + 9.59),
        ("PostToolUse", start + 9.92),
        ("PreToolUse", start + 10.52),
        ("PostToolUse", start + 12.76),
        ("Stop", start + 15.35),
        ("SessionEnd", 1000.0),
    ]


def test_a_live_session_has_no_stop_and_its_last_result_is_at_the_stated_time() -> None:
    live = DemoSession("s2", "A ticket", "Do it", (("Read", "a.py"),), (), ended=False)

    assert _times(live, 500.0) == [
        ("SessionStart", 500.0 - 6.36),
        ("UserPromptSubmit", 500.0 - 2.92),
        ("PreToolUse", 500.0 - 0.90),
        ("PostToolUse", 500.0),
    ]


def test_a_second_call_of_a_kind_takes_the_next_measured_gap_and_a_call_names_its_target() -> None:
    twice = DemoSession(
        "s3", "A ticket", "Do it", (("Read", "a.py"), ("Read", "b.py")), (), ended=False
    )

    events = session_events(twice, CWD, 100.0)

    # The second read: 0.58 after the first result, for 0.81.
    assert [at for _, at in events[-2:]] == [pytest.approx(100.0 - 0.81), pytest.approx(100.0)]
    assert events[-1][0]["tool_input"] == {"file_path": "/work/shop/b.py"}
    assert events[-1][0]["tool_use_id"] == "s3-1"
    assert events[2][0]["tool_use_id"] == events[3][0]["tool_use_id"] == "s3-0"

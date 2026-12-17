"""Only known empty, serial attempts on the same base justify a diagnostic retry."""

import pytest

from code_factory.runs.models import BUILD_UNVERIFIED_CODE, Run
from code_factory.runs.rules.recovery import empty_build_head, stalled_build_head
from runs_values import a_run, at


def empty(run_id: str, start: int) -> Run:
    return a_run(
        1,
        run_id,
        stage="build",
        started_at=at(start),
        ended_at=at(start + 1),
        settled_at=at(start + 1),
        head="base",
        commits=[],
        exit_code=BUILD_UNVERIFIED_CODE,
    )


def test_only_two_most_recent_runs_on_a_linked_retry_count() -> None:
    newest = empty("new", 4)
    history = [newest, empty("old", 2), a_run(1)]
    assert empty_build_head(history, "new") == "base"
    assert not empty_build_head(history, "")
    assert not empty_build_head(history, "old")
    assert not empty_build_head([newest], "new")


@pytest.mark.parametrize(
    "change",
    [
        {"stage": "spec"},
        {"exit_code": 1},
        {"commits": None},
        {"commits": ["change"]},
        {"uncommitted": True},
        {"halted": "owner"},
        {"limited_until": at(50)},
        {"ended_at": None},
        {"ended_at": at(0)},
        {"settled_at": None},
        {"attempt": 1},
        {"head": "other"},
    ],
)
def test_other_evidence_keeps_the_ordinary_handoff(change: dict[str, object]) -> None:
    pair = [empty("new", 4), empty("old", 2)]
    for index in (0, 1):
        history = pair.copy()
        history[index] = pair[index].model_copy(update=change)
        assert not empty_build_head(history, "new")


def test_concurrent_attempts_do_not_count_as_sequential_failures() -> None:
    assert not empty_build_head([empty("new", 2), empty("old", 2)], "new")


def test_only_three_settled_serial_empty_builds_can_pause_the_queue() -> None:
    history = [empty("new", 6), empty("mid", 4), empty("old", 2)]
    assert stalled_build_head(history) == "base"
    assert not stalled_build_head(history[:2])
    for change in (
        {"attempt": 1},
        {"head": "changed"},
        {"uncommitted": True},
        {"commits": None},
        {"settled_at": at(7)},
        {"halted": "owner"},
        {"limited_until": at(9)},
    ):
        assert not stalled_build_head(
            [history[0], history[1].model_copy(update=change), history[2]]
        )

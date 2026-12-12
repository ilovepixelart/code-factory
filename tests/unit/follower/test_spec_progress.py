"""The follower only pauses on positive evidence of two consecutive empty Spec runs."""

from datetime import UTC, datetime, timedelta

import pytest

from code_factory.follower.models import Card
from code_factory.follower.rules import plan_queue
from code_factory.follower.service.readiness import empty_spec_since
from code_factory.runs.models import RunView

NOW = datetime(2026, 12, 12, tzinfo=UTC)


def _run(seconds: int) -> RunView:
    return RunView(
        id=f"r{seconds}",
        ticket_id="CF-1",
        stage="spec",
        agent="writer",
        model="",
        state="finished",
        started_at=NOW + timedelta(seconds=seconds),
        ended_at=NOW + timedelta(seconds=seconds + 1),
        exit_code=0,
        commits=[],
    )


@pytest.mark.parametrize(
    "change",
    [
        {"commits": None},
        {"ended_at": None},
        {"commits": ["abc"]},
        {"uncommitted": True},
        {"state": "failed"},
        {"state": "running"},
        {"state": "stopped"},
        {"state": "limited"},
        {"stage": "build"},
        {"stage": "review"},
    ],
)
def test_progress_or_a_different_outcome_breaks_the_pair(change: dict[str, object]) -> None:
    first, second = _run(0), _run(2)
    assert empty_spec_since([second.model_copy(update=change), first]) is None
    assert empty_spec_since([second, first.model_copy(update=change)]) is None


def test_only_the_latest_sequential_pair_counts() -> None:
    assert empty_spec_since([_run(0)]) is None
    assert empty_spec_since([_run(0), _run(0)]) is None
    assert empty_spec_since([_run(2), _run(1), _run(0)]) == NOW + timedelta(seconds=1)


def test_a_stalled_ticket_does_not_consume_an_agent_slot() -> None:
    stalled = Card(id="CF-1", repository="sample", stage="spec", spec_stalled=True)
    next_up = Card(id="CF-2", repository="sample", stage="spec")
    held, started = plan_queue([stalled, next_up], [], slots={"sample": 1}, overall=None, limits={})
    assert held.requires_owner
    assert (started.id, started.reason) == ("CF-2", "")

"""The delivery service over a real database, with a scripted gh and fake neighbours."""

from unittest.mock import AsyncMock, Mock

import pytest

from code_factory.delivery.adapters.gh import ForbiddenCallError, guard
from code_factory.delivery.models import PullView
from code_factory.delivery.ports import Candidate, Switches
from code_factory.delivery.service import DeliveryService
from code_factory.platform.errors import DatabaseUnavailableError, UnavailableError
from delivery_fakes import (
    START,
    TIP,
    URL,
)


def test_gh_refuses_every_merge_shape_but_the_one() -> None:
    guard(["pr", "merge", URL, "--merge", "--match-head-commit", TIP])
    for argv in (
        ["pr", "merge", URL, "--admin"],
        ["pr", "merge", URL, "--squash", "--match-head-commit", TIP],
        ["pr", "merge", URL, "--merge"],
        ["pr", "merge", "--repo", "--merge", "--match-head-commit", TIP],
    ):
        with pytest.raises(ForbiddenCallError):
            guard(argv)


@pytest.mark.parametrize("failure_at", ["switches", "merge"])
async def test_unavailable_repository_does_not_starve_next_pull(failure_at: str) -> None:
    service = Mock(spec=DeliveryService)
    first = PullView(
        ticket_id="CF-1", repository="first", url=URL, shipped_head=TIP, since=START, read_at=START
    )
    second = first.model_copy(update={"ticket_id": "CF-2", "repository": "second"})
    service._open_pulls.return_value = [first, second]
    service._owner_holds = {}
    service._ports = Mock()
    enabled = Mock(merge_waits=False)
    unavailable = UnavailableError("repository unavailable")
    service._ports.places.switches = AsyncMock(
        side_effect=[unavailable if failure_at == "switches" else enabled, enabled]
    )
    service.merge.side_effect = [unavailable, None] if failure_at == "merge" else [None]

    assert await DeliveryService.merge_finished(service) == ["CF-2"]
    assert service.merge.await_args.args == ("CF-2",)


@pytest.mark.parametrize("step", ["ship_finished", "ship_added"])
@pytest.mark.parametrize("failure_at", ["settings", "operation"])
async def test_shipping_continues_after_unavailable_ticket(step: str, failure_at: str) -> None:
    candidates = [
        Candidate(id=name, repository=name, title=name, branch=name, column="build")
        for name in ("CF-1", "CF-2")
    ]
    ports = Mock()
    ports.tickets.candidates = AsyncMock(return_value=candidates)
    service = DeliveryService(Mock(), ports, Mock())
    enabled = Switches(ship=True)
    unavailable = UnavailableError("repository offline")
    ports.places.switches = AsyncMock(
        side_effect=[unavailable if failure_at == "settings" else enabled, enabled]
    )
    service.open_pulls = AsyncMock(return_value=[Mock(ticket_id=t.id) for t in candidates])
    operation = AsyncMock(return_value=Mock(shipped=True) if step == "ship_finished" else True)
    if failure_at == "operation":
        operation.side_effect = [unavailable, operation.return_value]
    if step == "ship_finished":
        service.ship = operation
    else:
        service.ship_added = operation

    report = await service.run_pass((step,))

    assert report.steps[step] == ("1 shipped" if step == "ship_finished" else "1 pushed")
    assert operation.await_args is not None
    assert operation.await_args.args[-1] in ("CF-2", candidates[1])


async def test_shipping_reports_shared_database_outage() -> None:
    ports = Mock()
    ticket = Candidate(id="CF-1", repository="sample", title="x", branch="topic", column="build")
    ports.tickets.candidates = AsyncMock(return_value=[ticket])
    ports.places.switches = AsyncMock(side_effect=DatabaseUnavailableError("database offline"))
    service = DeliveryService(Mock(), ports, Mock())

    report = await service.run_pass(("ship_finished",))

    assert report.steps == {"ship_finished": "failed: database offline"}
    assert report.failed_steps == ("ship_finished",)


@pytest.mark.parametrize("steps", [("refresh_pull",), ("ship_finished", "refresh_pull")])
async def test_unknown_step_rejects_entire_pass_before_work(steps: tuple[str, ...]) -> None:
    ports = Mock()
    ports.tickets.candidates = AsyncMock(return_value=[])
    service = DeliveryService(Mock(), ports, Mock())
    service.merge_finished = AsyncMock(return_value=[])

    with pytest.raises(ValueError, match="refresh_pull"):
        await service.run_pass(steps)

    ports.tickets.candidates.assert_not_awaited()
    service.merge_finished.assert_not_awaited()

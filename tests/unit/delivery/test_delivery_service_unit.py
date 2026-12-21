"""The delivery service over a real database, with a scripted gh and fake neighbours."""

from unittest.mock import AsyncMock, Mock

import pytest

from code_factory.delivery.adapters.gh import ForbiddenCallError, guard
from code_factory.delivery.models import LiveRead, MergeFacts, PullView
from code_factory.delivery.ports import Candidate, Switches
from code_factory.delivery.service import DeliveryService
from code_factory.delivery.service.base import delivery_attempt
from code_factory.platform.errors import (
    DatabaseBusyError,
    DatabaseUnavailableError,
    NotFoundError,
    UnavailableError,
)
from code_factory.repositories.service import UntrackedRepositoryError
from delivery_fakes import (
    START,
    TIP,
    URL,
)


def test_gh_refuses_every_merge_shape_but_the_one() -> None:
    guard(["pr", "merge", URL, "--merge", "--match-head-commit", TIP])
    for argv in (
        ["pr", "merge", URL, "--admin"],
        ["pr", "merge", URL, "--auto", "--match-head-commit", TIP],
        ["pr", "merge", URL, "--merge", "--match-head-commit", "--force"],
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


@pytest.mark.parametrize("error", [DatabaseBusyError, DatabaseUnavailableError])
@pytest.mark.parametrize("failure_at", ["switches", "merge"])
async def test_merge_pass_reports_shared_database_failure(
    error: type[UnavailableError], failure_at: str
) -> None:
    ports = Mock()
    ports.tickets.candidates = AsyncMock(return_value=[])
    ports.places.switches = AsyncMock(return_value=Switches(merge_waits=False))
    service = DeliveryService(Mock(), ports, Mock())
    service._finish_pending_merges = AsyncMock()
    service._open_pulls = AsyncMock(
        return_value=[
            PullView(
                ticket_id="CF-1",
                repository="sample",
                url=URL,
                shipped_head=TIP,
                since=START,
                read_at=START,
            )
        ]
    )
    service.merge = AsyncMock()
    failing_call = ports.places.switches if failure_at == "switches" else service.merge
    failing_call.side_effect = error("database offline")
    service.record_opened = AsyncMock(return_value=0)

    report = await service.run_pass(("merge_finished", "record_opened"))

    assert report.steps == {
        "merge_finished": "failed: database offline",
        "record_opened": "0 recorded",
    }
    assert report.failed_steps == ("merge_finished",)


@pytest.mark.parametrize("error", [DatabaseBusyError, DatabaseUnavailableError])
async def test_merge_pass_reports_database_failure_resolving_checkout(
    error: type[UnavailableError],
) -> None:
    ports = Mock()
    ports.tickets.candidates = AsyncMock(return_value=[])
    ports.places.switches = AsyncMock(return_value=Switches(merge_waits=False))
    ports.git.remote_url = AsyncMock(return_value="https://github.com/o/r.git")
    ports.places.root = AsyncMock(side_effect=error("database offline"))
    host = Mock(run=AsyncMock())
    service = DeliveryService(Mock(), ports, host)
    pull = PullView(
        ticket_id="CF-1",
        repository="sample",
        url=URL,
        shipped_head=TIP,
        head=TIP,
        base="main",
        state="open",
        since=START,
        read_at=START,
    )
    facts = MergeFacts(pull=pull, default_branch="main", checks_configured=False, checked="missing")
    live = LiveRead(state="open", base="main", head=TIP, merge_state="CLEAN")
    service._finish_pending_merges = AsyncMock()
    service._open_pulls = AsyncMock(return_value=[pull])
    service._facts = AsyncMock(return_value=("sample", facts))
    service._live = AsyncMock(return_value=live)
    service._check_automatic_policy = AsyncMock()
    service._record = AsyncMock()
    service._merged_meanwhile = AsyncMock(return_value=False)

    report = await service.run_pass(("merge_finished",))

    assert report.steps == {"merge_finished": "failed: database offline"}
    assert report.failed_steps == ("merge_finished",)
    host.run.assert_not_awaited()
    service._merged_meanwhile.assert_not_awaited()


@pytest.mark.parametrize("step", ["ship_finished", "ship_added"])
@pytest.mark.parametrize("failure_at", ["settings", "operation"])
@pytest.mark.parametrize("problem", [UnavailableError, NotFoundError])
async def test_shipping_continues_after_unavailable_ticket(
    step: str, failure_at: str, problem: type[UnavailableError | NotFoundError]
) -> None:
    candidates = [
        Candidate(id=name, repository=name, title=name, branch=name, column="build")
        for name in ("CF-1", "CF-2")
    ]
    ports = Mock()
    ports.tickets.candidates = AsyncMock(return_value=candidates)
    service = DeliveryService(Mock(), ports, Mock())
    enabled = Switches(ship=True)
    unavailable = problem("repository offline")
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


def test_untracked_checkout_is_distinct_from_a_missing_delivery_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG", logger="code_factory.delivery.service.base")
    with delivery_attempt("shipping", "sample", "CF-2"):
        raise UntrackedRepositoryError("unknown repository")
    with delivery_attempt("shipping", "sample", "CF-2"):
        raise NotFoundError("missing delivery record")
    assert [r.levelname for r in caplog.records] == ["DEBUG", "WARNING"]
    assert "registered checkout" in caplog.messages[0]
    assert "missing delivery record" in caplog.messages[1]

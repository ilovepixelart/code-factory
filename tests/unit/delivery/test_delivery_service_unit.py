"""The delivery service over a real database, with a scripted gh and fake neighbours."""

from unittest.mock import AsyncMock, Mock

import pytest

from code_factory.delivery.adapters.gh import ForbiddenCallError, guard
from code_factory.delivery.models import PullView
from code_factory.delivery.service import DeliveryService
from code_factory.platform.errors import UnavailableError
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

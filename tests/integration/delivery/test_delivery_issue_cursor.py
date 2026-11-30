"""GitHub issue pagination continues from a checkpoint owned by the current poll claim."""

from datetime import timedelta

from code_factory.delivery.repository import DeliveryRepository
from code_factory.platform.db import UnitOfWork
from delivery_fakes import START


async def test_issue_cursor_rejects_stale_claims_and_stale_pages(uow: UnitOfWork) -> None:
    key = "github:sample"
    newer = START + timedelta(minutes=1)

    async with uow() as session:
        repo = DeliveryRepository(session)
        assert await repo.issue_cursor(key) == ""
        assert not await repo.advance_issue_cursor(key, "", "page-2", START)
        assert await repo.claim_poll(key, START)
        assert await repo.advance_issue_cursor(key, "", "page-2", START)

    async with uow() as session:
        repo = DeliveryRepository(session)
        assert await repo.claim_poll(key, newer)
        assert await repo.issue_cursor(key) == "page-2"
        assert not await repo.advance_issue_cursor(key, "page-2", "stale", START)
        assert not await repo.advance_issue_cursor(key, "", "stale", newer)
        assert await repo.advance_issue_cursor(key, "page-2", "page-3", newer)

    async with uow() as session:
        repo = DeliveryRepository(session)
        assert await repo.issue_cursor(key) == "page-3"
        assert await repo.advance_issue_cursor(key, "page-3", "", newer)
        assert await repo.issue_cursor(key) == ""

"""Self-improvement evidence linking and the Factory summary provider."""

from code_factory.evals.models.improvements import LinkedFailure
from code_factory.evals.repository.improvements import ImprovementRepository
from code_factory.factory.models import ImprovementPage, Improvements
from code_factory.platform.db import UnitOfWork


class LinkedImprovements:
    """One transaction for each link or page of the improvement history."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def link(self, repository: str, failure_id: int, url: str) -> None:
        """Associate a negative scorer judgement with a PR owned by that repository."""
        async with self._uow() as session:
            await ImprovementRepository(session).link(repository, failure_id, url)

    async def failures(self, url: str) -> list[LinkedFailure]:
        """Read the failure evidence only when the owner opens a proposal."""
        async with self._uow() as session:
            return await ImprovementRepository(session).failures(url)

    async def newest(self, limit: int) -> Improvements:
        """The newest linked PRs for the Factory summary."""
        page = await self.page(limit)
        return Improvements(available=True, items=page.items)

    async def page(self, limit: int, cursor: str | None = None) -> ImprovementPage:
        """One page from a consistent database snapshot."""
        async with self._uow() as session:
            return await ImprovementRepository(session).page(limit, cursor)

"""Queries over the deliveries table. Every method runs in the session it is given."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.memory_extras.models import Delivery, Receipt
from code_factory.memory_extras.tables import MemoryDeliveryRow


class DeliveryRepository:
    """Which entries each run was given."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        run_id: str,
        ticket_id: str,
        repository: str,
        deliveries: Sequence[Delivery],
        at: datetime,
    ) -> None:
        """Store what a run was given; what the run already holds is kept as it is."""
        if not deliveries:
            return
        rows = [
            {
                "run_id": run_id,
                "repository": repository,
                "entry_id": delivery.entry_id,
                "ticket_id": ticket_id,
                "left_out": delivery.left_out,
                "delivered_at": at,
            }
            for delivery in deliveries
        ]
        await self._session.execute(insert(MemoryDeliveryRow).values(rows).on_conflict_do_nothing())

    async def receipts(self, repository: str) -> list[Receipt]:
        """Each run that was given an entry of the repository, oldest first.

        An entry cut by the budget was not given, so it has no receipt.
        """
        return (await self.receipts_for([repository])).get(repository, [])

    async def receipts_for(self, repositories: Sequence[str]) -> dict[str, list[Receipt]]:
        """Read selection evidence for the whole page in one query."""
        if not repositories:
            return {}
        row = MemoryDeliveryRow
        rows = await self._session.execute(
            select(row.repository, row.entry_id, row.run_id, row.ticket_id, row.delivered_at)
            .where(row.repository.in_(repositories), row.left_out.is_(False))
            .order_by(row.delivered_at, row.run_id, row.entry_id)
        )
        result: dict[str, list[Receipt]] = {}
        for repo, entry, run, ticket, at in rows:
            result.setdefault(repo, []).append(
                Receipt(entry_id=entry, run_id=run, ticket_id=ticket, at=at)
            )
        return result

    async def of_run(self, run_id: str) -> list[Delivery]:
        """Everything a run was handed, given or cut, by entry."""
        rows = await self._session.scalars(
            select(MemoryDeliveryRow)
            .where(MemoryDeliveryRow.run_id == run_id)
            .order_by(MemoryDeliveryRow.repository, MemoryDeliveryRow.entry_id)
        )
        return [Delivery(entry_id=r.entry_id, left_out=r.left_out) for r in rows]

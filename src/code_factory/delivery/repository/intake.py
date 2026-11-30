"""Intake intents and receipts, stored before and after writing the source-keyed ticket."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.delivery.tables import IntakeRow


class IntakeRepository:
    """Pending admissions and finished intake receipts."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def imported_tickets(self, repository: str) -> dict[str, str]:
        """The completed intake receipts, by source."""
        rows = await self._session.execute(
            select(IntakeRow.source, IntakeRow.ticket_id).where(
                IntakeRow.repository == repository, IntakeRow.ticket_id != ""
            )
        )
        return dict(rows.all())

    async def completed_sources(self, repository: str, sources: list[str]) -> set[str]:
        """Look up completed receipts for one page without loading the repository history."""
        rows = await self._session.scalars(
            select(IntakeRow.source).where(
                IntakeRow.repository == repository,
                IntakeRow.source.in_(sources),
                IntakeRow.ticket_id != "",
            )
        )
        return set(rows)

    async def pending_intake(self, repository: str) -> dict[str, str]:
        """The admitted sources whose intake has no completed receipt, by tracker."""
        rows = await self._session.execute(
            select(IntakeRow.source, IntakeRow.tracker).where(
                IntakeRow.repository == repository, IntakeRow.ticket_id == ""
            )
        )
        return dict(rows.all())

    async def reserve_intake(
        self, repository: str, source: str, tracker: str, now: datetime
    ) -> None:
        """Persist admission before creating a ticket in the other module."""
        await self._session.execute(
            pg_insert(IntakeRow)
            .values(
                repository=repository, source=source, tracker=tracker, ticket_id="", imported_at=now
            )
            .on_conflict_do_nothing()
        )

    async def record_intake(
        self, repository: str, source: str, tracker: str, ticket: str, now: datetime
    ) -> bool:
        """Complete an intent, preserving any receipt already written for the source."""
        done = await self._session.execute(
            pg_insert(IntakeRow)
            .values(
                repository=repository,
                source=source,
                tracker=tracker,
                ticket_id=ticket,
                imported_at=now,
            )
            .on_conflict_do_update(
                index_elements=[IntakeRow.repository, IntakeRow.source],
                set_={"ticket_id": ticket, "imported_at": now},
                where=IntakeRow.ticket_id == "",
            )
            .returning(IntakeRow.source)
        )
        return done.scalar_one_or_none() is not None

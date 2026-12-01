"""Membership checks on recorded ticket activity within a repository."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.tickets.tables import TicketActivityRow, TicketRow


async def has_record(
    session: AsyncSession, repository: str, number: int, kinds: Sequence[str], data: dict[str, Any]
) -> bool:
    """Match the repository, ticket, kind and JSON payload in one existence query."""
    row = TicketActivityRow
    matching = (
        select(row.id)
        .join(TicketRow, TicketRow.number == row.ticket_number)
        .where(
            TicketRow.repository == repository,
            row.ticket_number == number,
            row.kind.in_(kinds),
            row.data.contains(data),
        )
    )
    return bool(await session.scalar(select(matching.exists())))

"""Membership checks on recorded ticket activity within a repository."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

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


async def unanswered_latest(
    session: AsyncSession, numbers: Sequence[int], kind: str, answers: Sequence[str], field: str
) -> list[TicketActivityRow]:
    """Latest record per ticket, excluding records whose field already has a matching answer."""
    row = TicketActivityRow
    latest = aliased(
        row,
        select(row)
        .where(row.ticket_number.in_(numbers), row.kind == kind)
        .ext(distinct_on(row.ticket_number))
        .order_by(row.ticket_number, row.id.desc())
        .subquery(),
    )
    answered = select(row.id).where(
        row.ticket_number == latest.ticket_number,
        row.kind.in_(answers),
        row.data[field].astext == latest.data[field].astext,
    )
    return list(await session.scalars(select(latest).where(~answered.exists())))

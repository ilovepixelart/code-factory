"""Queries for interrupted merge commands and their local effects."""

from datetime import datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.delivery.models import DeliveryEvent, PullReading, PullView
from code_factory.delivery.rules import ticket_number
from code_factory.delivery.tables import EventRow, PullRow

OBSERVED = "GitHub reported a merge matching a recorded attempt"


async def observed_merge(
    session: AsyncSession, ticket: str, url: str, reading: PullReading, now: datetime
) -> DeliveryEvent | None:
    """Link an exact terminal observation to an unresolved intent, without claiming who acted."""
    e = EventRow
    observed_at = reading.merged_on_host or now
    latest = await session.scalar(
        select(e.kind)
        .where(
            e.ticket_number == ticket_number(ticket),
            e.url == url,
            e.head == reading.head,
            e.to_base == reading.base,
            or_(e.kind == "merge_started", and_(e.kind == "merge_failed", e.retry_at.is_(None))),
        )
        .order_by(e.id.desc())
        .limit(1)
    )
    if latest != "merge_started":
        return None
    return DeliveryEvent(
        ticket_id=ticket,
        url=url,
        head=reading.head,
        kind="merged_pull_request",
        by="github",
        at=observed_at,
        reason=OBSERVED,
    )


async def pending_merge_rows(session: AsyncSession) -> list[PullRow]:
    """The current pulls with a confirmed merge whose local effects remain."""
    e = EventRow
    rows = await session.scalars(
        select(PullRow)
        .join(e, and_(e.ticket_number == PullRow.ticket_number, e.url == PullRow.url))
        .where(
            e.kind == "merged_pull_request",
            ~e.finalized,
            PullRow.state == "merged",
            PullRow.head == e.head,
        )
    )
    return list(rows)


async def finalize_merge_row(session: AsyncSession, pull: PullView) -> None:
    """Settle the confirmed merge after local replay succeeds."""
    e = EventRow
    await session.execute(
        update(e)
        .where(
            e.ticket_number == ticket_number(pull.ticket_id),
            e.kind == "merged_pull_request",
            e.url == pull.url,
            e.head == pull.head,
        )
        .values(finalized=True)
    )

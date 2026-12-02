"""Queries for ticket relationships and their validation."""

from collections.abc import Iterable

from sqlalchemy import and_, delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.tickets.rules import MAX_NUMBER
from code_factory.tickets.tables import VISIBLE, TicketLinkRow, TicketRow

Links = dict[str, list[int]]

_ANCESTORS = text(
    """
    WITH RECURSIVE up(number) AS (
        SELECT linked_number FROM ticket_links WHERE ticket_number = :number AND kind = 'parent'
        UNION
        SELECT l.linked_number FROM ticket_links l JOIN up ON l.ticket_number = up.number
        WHERE l.kind = 'parent'
    )
    SELECT number FROM up
    """
)


class LinkQueries:
    """Read and replace links on the repository's transaction."""

    _session: AsyncSession

    async def link_graph(self, repository: str) -> list[tuple[int, int | None]]:
        """`(number, parent number or None)` of each ticket on the board of the repository."""
        parent = and_(
            TicketLinkRow.ticket_number == TicketRow.number, TicketLinkRow.kind == "parent"
        )
        rows = await self._session.execute(
            select(TicketRow.number, TicketLinkRow.linked_number)
            .outerjoin(TicketLinkRow, parent)
            .where(TicketRow.repository == repository, VISIBLE)
            .order_by(TicketRow.number)
        )
        return [(number, linked) for number, linked in rows.all()]

    async def missing(self, numbers: Iterable[int]) -> list[int]:
        """The numbers among `numbers` that are no ticket, in the order given."""
        wanted = list(dict.fromkeys(numbers))
        candidates = [number for number in wanted if number <= MAX_NUMBER]
        if not candidates:
            return wanted
        found = set(
            await self._session.scalars(
                select(TicketRow.number).where(
                    TicketRow.number.in_(candidates), TicketRow.trashed.is_(False)
                )
            )
        )
        return [number for number in wanted if number not in found]

    async def ancestors(self, number: int) -> set[int]:
        """Every ticket above `number` through its parents."""
        rows = await self._session.execute(_ANCESTORS, {"number": number})
        return {row[0] for row in rows}

    async def links_of(self, numbers: list[int]) -> dict[int, Links]:
        """Each ticket's links by kind, in the order they were written."""
        rows = await self._session.scalars(
            select(TicketLinkRow)
            .where(TicketLinkRow.ticket_number.in_(numbers))
            .order_by(TicketLinkRow.ticket_number, TicketLinkRow.kind, TicketLinkRow.position)
        )
        links: dict[int, Links] = {number: {} for number in numbers}
        for row in rows:
            links[row.ticket_number].setdefault(row.kind, []).append(row.linked_number)
        return links

    async def linking_to(self, number: int) -> list[int]:
        """Tickets that name this number as their parent or blocker."""
        return list(
            await self._session.scalars(
                select(TicketLinkRow.ticket_number).where(
                    TicketLinkRow.linked_number == number,
                    TicketLinkRow.kind.in_(("parent", "blocked_by")),
                )
            )
        )

    async def replace_links(self, number: int, kind: str, linked: list[int]) -> None:
        """Make `linked` the ticket's links of `kind`."""
        await self._session.execute(
            delete(TicketLinkRow).where(
                TicketLinkRow.ticket_number == number, TicketLinkRow.kind == kind
            )
        )
        self._session.add_all(
            TicketLinkRow(ticket_number=number, kind=kind, linked_number=other, position=index)
            for index, other in enumerate(dict.fromkeys(linked))
        )
        await self._session.flush()

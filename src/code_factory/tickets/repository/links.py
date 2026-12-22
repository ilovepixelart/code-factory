"""Queries for ticket relationships and their validation."""

from collections.abc import Iterable

from sqlalchemy import and_, delete, or_, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from code_factory.platform.errors import NotFoundError
from code_factory.tickets.models import PullRequestState
from code_factory.tickets.rules import MAX_NUMBER, ticket_id
from code_factory.tickets.tables import (
    BOARD_ORDER,
    VISIBLE,
    TicketLinkRow,
    TicketPullRequestRow,
    TicketRow,
)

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

    async def unmerged_blockers(self, number: int) -> list[tuple[int, str, str]]:
        """Number, repository and branch of each blocker still open, including archived ones."""
        link, ticket, pull = TicketLinkRow, TicketRow, TicketPullRequestRow
        rows = await self._session.execute(
            select(ticket.number, ticket.repository, ticket.branch, ticket.trashed)
            .select_from(link)
            .join(ticket, ticket.number == link.linked_number)
            .outerjoin(pull, pull.ticket_number == ticket.number)
            .where(
                link.ticket_number == number,
                link.kind == "blocked_by",
                or_(
                    ticket.trashed,
                    ~ticket.merged & pull.state.is_distinct_from(PullRequestState.MERGED),
                ),
            )
            .order_by(link.position)
        )
        found = []
        for blocker, repository, branch, trashed in rows:
            if trashed:
                raise NotFoundError(
                    f"{ticket_id(blocker)} does not exist; list the tickets to find its id"
                )
            found.append((blocker, repository, branch))
        return found

    async def link_graph(self, repository: str) -> list[tuple[int, int | None]]:
        """`(number, parent number or None)` of each ticket on the board of the repository."""
        target = aliased(TicketRow)
        parent = and_(
            TicketLinkRow.ticket_number == TicketRow.number, TicketLinkRow.kind == "parent"
        )
        rows = await self._session.execute(
            select(TicketRow.number, target.number)
            .outerjoin(TicketLinkRow, parent)
            .outerjoin(target, (target.number == TicketLinkRow.linked_number) & ~target.trashed)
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

    async def board_rows(self) -> list[TicketRow]:
        """The board and its direct neighbours, including links across repositories.

        Archived tickets still count as blockers and children. No card can refer to a
        disconnected archive row, so keep that history out of the board's stage assessment.
        """
        t, link = TicketRow, TicketLinkRow
        active = select(t.number).where(VISIBLE, ~t.archived).cte("active")
        outgoing = select(link.linked_number).join(active, link.ticket_number == active.c.number)
        incoming = select(link.ticket_number).join(active, link.linked_number == active.c.number)
        related = outgoing.union_all(incoming)
        query = (
            select(t).where(VISIBLE, or_(~t.archived, t.number.in_(related))).order_by(*BOARD_ORDER)
        )
        return list(await self._session.scalars(query))

    async def links_of(
        self, numbers: list[int], *, include_deleted: bool = False
    ) -> dict[int, Links]:
        """Each ticket's links by kind, in the order they were written."""
        rows = await self._session.scalars(
            select(TicketLinkRow)
            .join(TicketRow, TicketRow.number == TicketLinkRow.linked_number)
            .where(
                TicketLinkRow.ticket_number.in_(numbers),
                true() if include_deleted else ~TicketRow.trashed,
            )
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
                select(TicketLinkRow.ticket_number)
                .join(TicketRow, TicketRow.number == TicketLinkRow.ticket_number)
                .where(
                    ~TicketRow.trashed,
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

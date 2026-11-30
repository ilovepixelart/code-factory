"""Persistent tracker relations, resolved against the repository's own source-keyed tickets."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from code_factory.tickets.models import IntakeLink
from code_factory.tickets.tables import IntakeLinkRow, TicketRow


class IntakeLinks:
    """External tracker links and their local ticket pairs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def remember(self, repository: str, edges: Sequence[IntakeLink]) -> None:
        """Persist links before the ticket can be created or queued."""
        values = [
            {
                "repository": repository,
                "source": edge.source,
                "kind": edge.kind,
                "target": edge.target,
            }
            for edge in dict.fromkeys(edges)
            if edge.target and edge.source != edge.target
        ]
        if values:
            await self._session.execute(
                insert(IntakeLinkRow).values(values).on_conflict_do_nothing()
            )

    async def ready(self, repository: str) -> list[tuple[IntakeLinkRow, int, int]]:
        """Unsettled links whose two visible ticket ids are now known."""
        source, target = aliased(TicketRow), aliased(TicketRow)
        rows = await self._session.execute(
            select(IntakeLinkRow, source.number, target.number)
            .join(
                source,
                (source.repository == IntakeLinkRow.repository)
                & (source.source == IntakeLinkRow.source)
                & ~source.trashed,
            )
            .join(
                target,
                (target.repository == IntakeLinkRow.repository)
                & (target.source == IntakeLinkRow.target)
                & ~target.trashed,
            )
            .where(IntakeLinkRow.repository == repository, ~IntakeLinkRow.settled)
            .order_by(IntakeLinkRow.source, IntakeLinkRow.kind, IntakeLinkRow.target)
        )
        return [(edge, child, parent) for edge, child, parent in rows]

    async def blockers(self, numbers: Sequence[int]) -> dict[int, list[str]]:
        """The source URLs of blockers whose ticket links are still pending."""
        rows = await self._session.execute(
            select(TicketRow.number, IntakeLinkRow.target)
            .join(
                IntakeLinkRow,
                (IntakeLinkRow.repository == TicketRow.repository)
                & (IntakeLinkRow.source == TicketRow.source),
            )
            .where(
                TicketRow.number.in_(numbers),
                ~IntakeLinkRow.settled,
                IntakeLinkRow.kind == "blocked_by",
            )
            .order_by(TicketRow.number, IntakeLinkRow.target)
        )
        found: dict[int, list[str]] = {}
        for number, target in rows:
            found.setdefault(number, []).append(target)
        return found

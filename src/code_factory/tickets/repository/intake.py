"""Persistent tracker relations, resolved against the repository's own source-keyed tickets."""

from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import Exists

from code_factory.tickets.models import IntakeLink
from code_factory.tickets.repository.activity import ActivityQueries
from code_factory.tickets.rules import ticket_id
from code_factory.tickets.rules.documents import BLOCKER_RELEASED, BLOCKER_WAITING
from code_factory.tickets.tables import (
    VISIBLE,
    IntakeLinkRow,
    TicketActivityRow,
    TicketLinkRow,
    TicketRow,
)


class IntakeLinks(ActivityQueries):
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

    async def source_repository(self, number: int) -> str | None:
        """The repository lock to take before completing a source-keyed ticket."""
        return await self._session.scalar(
            select(TicketRow.repository).where(
                TicketRow.number == number, TicketRow.source != "", ~TicketRow.merged
            )
        )

    async def record_waits(self, repository: str, sources: Collection[str], at: datetime) -> None:
        """Append one activity record for each newly observed wait under the repository lock."""
        target = aliased(TicketRow)
        child, edge = TicketRow, IntakeLinkRow
        local = (
            select(TicketLinkRow.ticket_number)
            .where(
                TicketLinkRow.ticket_number == child.number,
                TicketLinkRow.linked_number == target.number,
                TicketLinkRow.kind == "blocked_by",
            )
            .exists()
        )
        rows = await self._session.execute(
            select(child.number, edge.target)
            .join(edge, (edge.repository == child.repository) & (edge.source == child.source))
            .outerjoin(
                target,
                (target.repository == edge.repository)
                & (target.source == edge.target)
                & ~target.trashed,
            )
            .where(
                child.repository == repository,
                child.source.in_(sources),
                VISIBLE,
                ~child.merged,
                edge.kind == "blocked_by",
                or_(~edge.settled, local),
                or_(target.number.is_(None), ~target.merged),
                ~self._recorded(BLOCKER_WAITING),
            )
            .order_by(child.number, edge.target)
        )
        for number, source in rows:
            await self.append_activity(number, (at, BLOCKER_WAITING, "intake"), {"source": source})

    async def record_releases(
        self, repository: str, number: int, source: str, at: datetime
    ) -> None:
        """Release observed waits for tickets that still hold the completed local blocker."""
        child, edge, link = TicketRow, IntakeLinkRow, TicketLinkRow
        rows = await self._session.scalars(
            select(child.number)
            .join(link, link.ticket_number == child.number)
            .join(edge, (edge.repository == child.repository) & (edge.source == child.source))
            .where(
                child.repository == repository,
                VISIBLE,
                link.kind == "blocked_by",
                link.linked_number == number,
                edge.kind == "blocked_by",
                edge.target == source,
                edge.settled,
                self._recorded(BLOCKER_WAITING),
                ~self._recorded(BLOCKER_RELEASED),
            )
            .order_by(child.number)
        )
        data = {"source": source, "ticket": ticket_id(number)}
        for child_number in rows:
            await self.append_activity(child_number, (at, BLOCKER_RELEASED, "intake"), data)

    @staticmethod
    def _recorded(kind: str) -> Exists:
        return (
            select(TicketActivityRow.id)
            .where(
                TicketActivityRow.ticket_number == TicketRow.number,
                TicketActivityRow.kind == kind,
                TicketActivityRow.data["source"].astext == IntakeLinkRow.target,
            )
            .exists()
        )

    async def ready(self, repository: str) -> list[tuple[IntakeLinkRow, int, int, bool]]:
        """Unsettled links whose two visible ticket ids are now known."""
        source, target = aliased(TicketRow), aliased(TicketRow)
        rows = await self._session.execute(
            select(IntakeLinkRow, source.number, target.number, target.merged)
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
        return [(edge, child, blocker, merged) for edge, child, blocker, merged in rows]

    async def blockers(self, numbers: Sequence[int]) -> dict[int, list[str]]:
        """The source URLs of blockers whose ticket links are still pending."""
        target = aliased(TicketRow)
        deleted = (
            select(target.number)
            .where(
                target.repository == IntakeLinkRow.repository,
                target.source == IntakeLinkRow.target,
                target.trashed,
            )
            .exists()
        )
        rows = await self._session.execute(
            select(TicketRow.number, IntakeLinkRow.target)
            .join(
                IntakeLinkRow,
                (IntakeLinkRow.repository == TicketRow.repository)
                & (IntakeLinkRow.source == TicketRow.source),
            )
            .where(
                TicketRow.number.in_(numbers),
                ~TicketRow.trashed,
                ~deleted,
                ~IntakeLinkRow.settled,
                IntakeLinkRow.kind == "blocked_by",
            )
            .order_by(TicketRow.number, IntakeLinkRow.target)
        )
        found: dict[int, list[str]] = {}
        for number, target in rows:
            found.setdefault(number, []).append(target)
        return found

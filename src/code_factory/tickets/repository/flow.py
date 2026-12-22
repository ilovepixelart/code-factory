"""Narrow projections for Flow. Leave descriptions, documents and other card data in the DB."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import BigInteger, Nullable, any_, bindparam, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.tickets.models import Column, PullRequestState
from code_factory.tickets.rules import column_of
from code_factory.tickets.tables import VISIBLE, TicketLinkRow, TicketPullRequestRow, TicketRow


@dataclass(frozen=True, slots=True)
class FlowRow:
    """The fields used by the report, before attaching causes and stage changes."""

    number: int
    repository: str
    title: str
    branch: str
    archived: bool
    created_at: datetime
    stage: Column


class FlowQueries:
    """Select candidates for the requested repositories in one read."""

    _session: AsyncSession

    async def flow_rows(
        self,
        repositories: Sequence[str],
        numbers: list[int] | None,
        stages: Sequence[Column] | None,
        related: list[int],
    ) -> list[FlowRow]:
        """Include potential fixes. The service checks their visible links and repository."""
        row, pull = TicketRow, TicketPullRequestRow
        query = (
            select(
                row.number,
                row.repository,
                row.title,
                row.branch,
                row.archived,
                row.created_at,
                row.merged,
                Nullable(pull.state),
            )
            .outerjoin(pull, pull.ticket_number == row.number)
            .where(row.repository.in_(repositories), VISIBLE)
        )
        if numbers is not None:
            query = query.where(
                row.number == any_(bindparam("ids", numbers, type_=ARRAY(BigInteger)))
            )
        if stages is not None and set(stages) <= {Column.BUILD, Column.REVIEW}:
            # A candidate needs a branch or an open PR. Keep the canonical stage rule below.
            wanted = ~row.merged & or_(row.branch != "", pull.state == PullRequestState.OPEN)
            if related:
                targets = any_(bindparam("related", related, type_=ARRAY(BigInteger)))
                links = select(TicketLinkRow.ticket_number).where(
                    TicketLinkRow.kind == "caused_by", TicketLinkRow.linked_number == targets
                )
                wanted = or_(wanted, row.number == targets, row.number.in_(links))
            query = query.where(wanted)
        rows = await self._session.execute(query.order_by(row.number))
        return [
            FlowRow(
                number,
                repository,
                title,
                branch,
                archived,
                created,
                column_of(branch, PullRequestState(state) if state is not None else None, merged),
            )
            for number, repository, title, branch, archived, created, merged, state in rows
        ]

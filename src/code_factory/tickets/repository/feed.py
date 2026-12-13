"""Bounded ticket history reads for timeline and activity feeds."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from code_factory.tickets.tables import TicketActivityRow


class FeedQueries:
    """Read the rows needed for a page, including paired run finishes."""

    _session: AsyncSession

    async def timeline_rows(
        self,
        number: int,
        kinds: list[str] | None,
        limit: int,
        after: tuple[datetime, int | None] | None,
        *,
        newest_first: bool,
    ) -> list[TicketActivityRow]:
        """A chronological page, with ascending IDs for ties in either direction."""
        row = TicketActivityRow
        query = select(row).where(row.ticket_number == number)
        if kinds is not None:
            query = query.where(row.kind.in_(kinds))
        if after is not None:
            moment, last_id = after
            beyond = row.at < moment if newest_first else row.at > moment
            if last_id is not None:
                beyond = or_(beyond, and_(row.at == moment, row.id > last_id))
            query = query.where(beyond)
        order = row.at.desc() if newest_first else row.at
        return list(await self._session.scalars(query.order_by(order, row.id).limit(limit)))

    async def recovery_activity(self, since: datetime, until: datetime) -> list[TicketActivityRow]:
        """Read only linked starts and potential evidence for those tickets in this window."""
        row = TicketActivityRow
        window = and_(row.at >= since, row.at < until)
        linked = and_(
            row.kind == "run.started",
            row.by == "board",
            row.data["retry_of"].astext.is_not(None),
        )
        tickets = select(row.ticket_number).where(window, linked)
        evidence = and_(
            row.kind.in_(("edited", "document", "review_submitted")),
            row.ticket_number.in_(tickets),
        )
        return list(
            await self._session.scalars(
                select(row)
                .where(
                    window,
                    or_(linked, evidence),
                )
                .order_by(row.at, row.id)
            )
        )

    async def selected_activity(
        self, numbers: list[int], kinds: frozenset[str], newest: int
    ) -> list[TicketActivityRow]:
        """Each ticket's selected kinds and newest entries in write order."""
        row = TicketActivityRow
        recency = func.row_number().over(
            partition_by=row.ticket_number, order_by=(row.at.desc(), row.id.desc())
        )
        ranked = (
            select(row, recency.label("recency")).where(row.ticket_number.in_(numbers)).subquery()
        )
        entry = aliased(row, ranked)
        rows = await self._session.scalars(
            select(entry)
            .where(or_(entry.kind.in_(sorted(kinds)), ranked.c.recency <= newest))
            .order_by(entry.id)
        )
        return list(rows)

    async def feed_of(self, number: int, limit: int) -> list[TicketActivityRow]:
        """The newest visible entries, plus the finish records needed to fold those runs."""
        row = TicketActivityRow
        start = aliased(row)
        run = func.coalesce(row.data["run"].astext, "")
        has_start = (
            select(start.id)
            .where(
                start.ticket_number == number,
                start.kind == "run.started",
                func.coalesce(start.data["run"].astext, "") == run,
            )
            .exists()
        )
        recent = await self._session.scalars(
            select(row)
            .where(row.ticket_number == number, or_(row.kind != "run.ended", ~has_start))
            .order_by(row.at.desc(), row.id.desc())
            .limit(limit)
        )
        visible = list(recent)
        runs = [
            str(item.data["run"])
            for item in visible
            if item.kind == "run.started" and item.data.get("run") not in (None, "")
        ]
        if runs:
            visible.extend(await self._run_finishes(number, runs))
        # The feed merger preserves this order for equal timestamps.
        return sorted(visible, key=lambda item: item.id)

    async def _run_finishes(self, number: int, runs: Sequence[str]) -> list[TicketActivityRow]:
        row = TicketActivityRow
        run = row.data["run"].astext
        newest = await self._session.scalars(
            select(row)
            .where(row.ticket_number == number, row.kind == "run.ended", run.in_(runs))
            .ext(distinct_on(run))
            .order_by(run, row.at.desc(), row.id.desc())
        )
        return list(newest)

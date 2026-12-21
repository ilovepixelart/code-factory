"""Queries over the delivery tables. Every method runs in the session it is given."""

from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from code_factory.delivery.models import DeliveryEvent, PullHistory, PullReading, PullView
from code_factory.delivery.repository.intake import IntakeRepository
from code_factory.delivery.repository.merges import (
    finalize_merge_row,
    observed_merge,
    pending_merge_rows,
)
from code_factory.delivery.rules import entered_since, ticket_id, ticket_number
from code_factory.delivery.tables import (
    AtlassianSiteRow,
    EventRow,
    PollRow,
    PullHistoryRow,
    PullRow,
)

POLL_EVERY = timedelta(seconds=60)


def _view(row: PullRow) -> PullView:
    return PullView(
        ticket_id=ticket_id(row.ticket_number),
        repository=row.repository,
        url=row.url,
        title=row.title,
        state=row.state,  # ty: ignore[invalid-argument-type]
        review=row.review,
        ci=row.ci,  # ty: ignore[invalid-argument-type]
        other_ci=row.other_ci,
        own_pending=row.own_pending,
        head=row.head,
        base=row.base,
        draft=row.draft,
        conflict=row.conflict,
        reviewed=row.reviewed,
        merge_state=row.merge_state,
        additions=row.additions,
        deletions=row.deletions,
        changed_files=row.changed_files,
        file_paths=row.file_paths,
        created_on_host=row.created_on_host,
        updated_on_host=row.updated_on_host,
        merged_on_host=row.merged_on_host,
        first_review_at=row.first_review_at,
        shipped_head=row.shipped_head,
        read_at=row.read_at,
        since=row.since,
    )


def _event(row: EventRow) -> DeliveryEvent:
    return DeliveryEvent(
        id=row.id,
        ticket_id=ticket_id(row.ticket_number),
        kind=row.kind,  # ty: ignore[invalid-argument-type]
        url=row.url,
        head=row.head,
        reason=row.reason,
        by=row.by,
        from_base=row.from_base,
        to_base=row.to_base,
        retry_at=row.retry_at,
        at=row.at,
    )


class DeliveryRepository(IntakeRepository):
    """Pull requests, events, polls and intake."""

    async def atlassian_site(self, profile: str) -> str:
        """Return the profile's site, or an empty hostname before setup."""
        row = await self._session.get(AtlassianSiteRow, profile)
        return row.hostname if row else ""

    async def save_atlassian_site(self, profile: str, hostname: str) -> None:
        """Replace this profile's site in one statement."""
        statement = pg_insert(AtlassianSiteRow).values(profile=profile, hostname=hostname)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[AtlassianSiteRow.profile], set_={"hostname": hostname}
            )
        )

    async def pulls(self, ids: Iterable[str]) -> dict[str, PullView]:
        """The recorded pull requests of the tickets, by id."""
        numbers = [ticket_number(i) for i in ids]
        rows = await self._session.scalars(
            select(PullRow).where(PullRow.ticket_number.in_(numbers))
        )
        return {view.ticket_id: view for view in map(_view, rows)}

    async def open_paths(self, repositories: set[str]) -> list[tuple[str, str, list[str]]]:
        """Open pull files in ticket order, scoped to repositories with eligible tickets."""
        rows = await self._session.execute(
            select(PullRow.repository, PullRow.ticket_number, PullRow.file_paths)
            .where(PullRow.repository.in_(repositories), PullRow.state == "open")
            .order_by(PullRow.ticket_number)
        )
        return [(repo, ticket_id(number), paths) for repo, number, paths in rows if paths]

    async def open_pulls(self) -> list[PullView]:
        """Every recorded open pull request."""
        rows = await self._session.scalars(select(PullRow).where(PullRow.state == "open"))
        return [_view(row) for row in rows]

    async def refresh_candidates(self, cutoff: datetime) -> list[tuple[PullView, datetime | None]]:
        """Open pulls with the latest recent push of their shipped head, using one query."""
        pushed_at = (
            select(func.max(EventRow.at))
            .where(
                EventRow.ticket_number == PullRow.ticket_number,
                EventRow.head == PullRow.shipped_head,
                EventRow.at > cutoff,
                or_(
                    EventRow.kind == "ship_pushed",
                    and_(EventRow.kind == "branch_pushed", EventRow.url == PullRow.url),
                ),
            )
            .correlate(PullRow)
            .scalar_subquery()
        )
        result = await self._session.execute(
            select(PullRow, pushed_at).where(PullRow.state == "open")
        )
        return [(_view(row), pushed) for row, pushed in result]

    async def history(self, since: datetime, until: datetime) -> list[PullHistory]:
        """Pulls opened or merged in the window, with the lifetime outcomes for each ticket."""
        pull = PullHistoryRow
        related = aliased(PullHistoryRow)
        ends = (
            select(func.array_agg(func.coalesce(related.merged_at, related.closed_at)))
            .select_from(related)
            .where(related.ticket_number == pull.ticket_number)
            .scalar_subquery()
        )
        result = await self._session.execute(
            select(pull, ends)
            .where(
                or_(
                    and_(pull.opened_at >= since, pull.opened_at < until),
                    and_(pull.merged_at >= since, pull.merged_at < until),
                )
            )
            .order_by(pull.opened_at, pull.url)
        )
        return [
            PullHistory(
                ticket_id=ticket_id(row.ticket_number),
                repository=row.repository,
                url=row.url,
                state=row.state,  # ty: ignore[invalid-argument-type]
                opened_at=row.opened_at,
                merged_at=row.merged_at,
                closed_at=row.closed_at,
                first_review_at=row.first_review_at,
                changed_lines=row.changed_lines,
                ticket_pulls=len(outcomes),
                ticket_ends=tuple(end for end in outcomes if end is not None),
            )
            for row, outcomes in result
        ]

    async def merged_ticket(self, url: str) -> str | None:
        """Return the canonical ticket ID for a recorded merge."""
        pull = PullHistoryRow
        number = await self._session.scalar(
            select(pull.ticket_number).where(pull.url == url, pull.merged_at.is_not(None))
        )
        return ticket_id(number) if number is not None else None

    async def known_urls(self, repository: str) -> set[str]:
        """The pull request urls recorded for the repository."""
        rows = await self._session.scalars(
            select(PullRow.url).where(PullRow.repository == repository)
        )
        return set(rows)

    @staticmethod
    def _accepts_reading(
        row: PullRow | None, url: str, expected_head: str | None, reading: PullReading
    ) -> bool:
        if expected_head is not None and (
            row is None or (row.url, row.shipped_head, row.state) != (url, expected_head, "open")
        ):
            return False
        return not (
            row is not None
            and row.url == url
            and row.state == "merged"
            and reading.state != "merged"
        )

    @staticmethod
    def _matches_shipment(
        row: PullRow | None, repository: str, url: str, reading: PullReading
    ) -> bool:
        return (
            row is not None
            and (row.repository, row.url, row.shipped_head) == (repository, url, reading.head)
            and reading.state == "merged"
            and bool(reading.head)
            and bool(reading.base)
        )

    async def record_pull(  # noqa: PLR0913  # guard the expected head before recording
        self,
        ticket: str,
        repository: str,
        url: str,
        reading: PullReading,
        now: datetime,
        *,
        expected_head: str | None = None,
    ) -> bool:
        """Record the reading if the expected shipped head still belongs to this open pull."""
        number = ticket_number(ticket)
        row = await self._session.get(
            PullRow, number, with_for_update=expected_head is not None or reading.state == "merged"
        )
        if not self._accepts_reading(row, url, expected_head, reading):
            return False
        matches_shipment = self._matches_shipment(row, repository, url, reading)
        last = (row.state, row.ci, row.head, row.since) if row and row.url == url else None
        since = entered_since(last, reading, now)  # ty: ignore[invalid-argument-type]
        values = reading.model_dump() | {"url": url, "read_at": now, "since": since}
        if row is not None and row.url == url and not reading.title:
            values["title"] = row.title
        if row is None or row.url != url or not row.shipped_head:
            values["shipped_head"] = await self._recorded_ship(number, url, reading.head)
        if row is None:
            self._session.add(PullRow(ticket_number=number, repository=repository, **values))
        else:
            for name, value in values.items():
                setattr(row, name, value)
        await self._session.flush()
        if url:
            await self._remember_pull(number, repository, url, reading, now)
        if (
            matches_shipment
            and (observed := await observed_merge(self._session, ticket, url, reading, now))
            is not None
        ):
            await self.record(observed)
        return True

    async def pending_merges(self) -> list[PullView]:
        """Confirmed merges of current pulls whose local effects still need to complete."""
        return [_view(row) for row in await pending_merge_rows(self._session)]

    async def finalize_merge(self, pull: PullView) -> None:
        """Settle a confirmed merge after its local effects completed."""
        await finalize_merge_row(self._session, pull)

    async def _recorded_ship(self, number: int, url: str, head: str) -> str:
        """Recover a shipped head when the host reading arrived after its delivery event."""
        if not url or not head:
            return ""
        recorded = await self._session.scalar(
            select(EventRow.head)
            .where(
                EventRow.ticket_number == number,
                EventRow.url == url,
                EventRow.head == head,
                EventRow.kind.in_(("pull_request", "branch_pushed")),
            )
            .limit(1)
        )
        return recorded or ""

    async def _remember_pull(
        self, number: int, repository: str, url: str, reading: PullReading, now: datetime
    ) -> None:
        pull = PullHistoryRow
        changed = (
            reading.additions + reading.deletions
            if reading.additions is not None and reading.deletions is not None
            else None
        )
        statement = pg_insert(pull).values(
            url=url,
            ticket_number=number,
            repository=repository,
            state=reading.state,
            title=reading.title,
            opened_at=reading.created_on_host or now,
            merged_at=reading.merged_on_host or (now if reading.state == "merged" else None),
            closed_at=now if reading.state == "closed" else None,
            first_review_at=reading.first_review_at,
            changed_lines=changed,
        )
        incoming = statement.excluded
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[pull.url],
                set_={
                    "state": case((pull.merged_at.is_not(None), "merged"), else_=incoming.state),
                    "title": func.coalesce(func.nullif(incoming.title, ""), pull.title),
                    "opened_at": reading.created_on_host or pull.opened_at,
                    "merged_at": (
                        reading.merged_on_host or func.coalesce(pull.merged_at, incoming.merged_at)
                    ),
                    "closed_at": case(
                        (
                            incoming.state == "closed",
                            func.coalesce(pull.closed_at, incoming.closed_at),
                        ),
                        (incoming.state == "", pull.closed_at),
                        else_=None,
                    ),
                    "first_review_at": func.least(pull.first_review_at, incoming.first_review_at),
                    "changed_lines": func.coalesce(incoming.changed_lines, pull.changed_lines),
                },
            )
        )

    async def set_shipped(self, ticket: str, head: str) -> None:
        """The commit the board shipped to the recorded pull request."""
        await self._session.execute(
            update(PullRow)
            .where(PullRow.ticket_number == ticket_number(ticket))
            .values(shipped_head=head)
        )

    async def _mark_merged(self, ticket: str, url: str, at: datetime) -> None:
        """Mark this pull merged, even if its ticket now points to a replacement."""
        number = ticket_number(ticket)
        await self._session.execute(
            update(PullRow)
            .where(PullRow.ticket_number == number, PullRow.url == url)
            .values(state="merged")
        )
        pull = PullHistoryRow
        await self._session.execute(
            update(pull)
            .where(pull.ticket_number == number, pull.url == url)
            .values(state="merged", merged_at=func.least(pull.merged_at, at), closed_at=None)
        )

    async def record(self, event: DeliveryEvent) -> bool:
        """Append the event; false when its once-only index already holds it."""
        values = event.model_dump(exclude={"id", "ticket_id"})
        done = await self._session.execute(
            pg_insert(EventRow)
            .values(ticket_number=ticket_number(event.ticket_id), **values)
            .on_conflict_do_nothing()
            .returning(EventRow.id)
        )
        recorded = done.scalar_one_or_none() is not None
        if event.kind == "merged_pull_request" and event.url:
            await self._mark_merged(event.ticket_id, event.url, event.at)
        elif event.kind == "pull_request" and event.url:
            pull = PullHistoryRow
            await self._session.execute(
                update(pull)
                .where(pull.ticket_number == ticket_number(event.ticket_id), pull.url == event.url)
                .values(opened_at=func.least(pull.opened_at, event.at))
            )
        return recorded

    async def events(self, ids: Iterable[str]) -> dict[str, list[DeliveryEvent]]:
        """Each ticket's events, oldest first."""
        numbers = [ticket_number(i) for i in ids]
        rows = await self._session.scalars(
            select(EventRow).where(EventRow.ticket_number.in_(numbers)).order_by(EventRow.id)
        )
        found: dict[str, list[DeliveryEvent]] = {}
        for row in rows:
            event = _event(row)
            found.setdefault(event.ticket_id, []).append(event)
        return found

    async def claim_poll(self, key: str, now: datetime, every: timedelta = POLL_EVERY) -> bool:
        """Reserve an attempt for this key and interval across delivery processes."""
        cutoff = now - every
        claimed = await self._session.execute(
            pg_insert(PollRow)
            .values(key=key, listed_at=now)
            .on_conflict_do_update(
                index_elements=[PollRow.key],
                set_={"listed_at": now},
                where=PollRow.listed_at <= cutoff,
            )
            .returning(PollRow.key)
        )
        return claimed.scalar_one_or_none() is not None

    async def issue_cursor(self, key: str) -> str:
        """Read the next GitHub issue page, or start a fresh listing."""
        cursor = await self._session.scalar(select(PollRow.issue_cursor).where(PollRow.key == key))
        return cursor or ""

    async def advance_issue_cursor(
        self, key: str, previous: str, following: str, claimed_at: datetime
    ) -> bool:
        """Checkpoint a completed page while this poll still owns the saved cursor."""
        advanced = await self._session.execute(
            update(PollRow)
            .where(
                PollRow.key == key,
                PollRow.listed_at == claimed_at,
                PollRow.issue_cursor == previous,
            )
            .values(issue_cursor=following)
            .returning(PollRow.key)
        )
        return advanced.scalar_one_or_none() is not None

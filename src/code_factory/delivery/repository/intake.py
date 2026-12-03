"""Intake intents and receipts, stored before and after writing the source-keyed ticket."""

from datetime import datetime
from typing import NamedTuple

from sqlalchemy import Text, and_, any_, bindparam, func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.delivery.models import TrackerItem
from code_factory.delivery.tables import IntakeRow
from code_factory.platform.errors import ConflictError


class _IssueRef(NamedTuple):
    namespace: str
    external_id: str
    url: str


class IntakeRepository:
    """Pending admissions and finished intake receipts."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def imported_tickets(self, repository: str) -> dict[str, str]:
        """The completed intake receipts, by source."""
        rows = await self._session.execute(
            select(IntakeRow.source, IntakeRow.ticket_id).where(
                IntakeRow.repository == repository, IntakeRow.ticket_id != ""
            )
        )
        return dict(rows.all())

    async def completed_sources(self, repository: str, sources: list[str]) -> set[str]:
        """Look up completed receipts for one page without loading the repository history."""
        rows = await self._session.scalars(
            select(IntakeRow.source).where(
                IntakeRow.repository == repository,
                IntakeRow.source.in_(sources),
                IntakeRow.ticket_id != "",
            )
        )
        return set(rows)

    async def bind_tracker_sources(
        self, repository: str, tracker: str, items: list[TrackerItem], now: datetime
    ) -> dict[str, str]:
        """Bind observed provider identities to permanent ticket sources before ticket creation."""
        sources: dict[str, str] = {}
        if not any(item.external_id or item.reference_ids for item in items):
            return sources
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended("tracker:" + repository, 0)))
        )
        # A page can contain many children of the same parent. Bind each distinct
        # observation once, retaining provider IDs and URL aliases for conflict checks.
        references = dict.fromkeys(
            _IssueRef(item.namespace, external_id, url)
            for item in items
            for url, external_id in item.reference_ids.items()
        )
        replay = await self._replay_sources(repository, tracker, items, references)
        if replay is not None:
            return replay
        for ref in references:
            sources[ref.url] = await self._bind_issue(repository, tracker, ref, now, reference=True)
        for item in items:
            if item.external_id:
                sources[item.url] = await self._bind_issue(
                    repository,
                    tracker,
                    _IssueRef(item.namespace, item.external_id, item.url),
                    now,
                    reference=False,
                )
        targets = {target for item in items for target in (item.parent, *item.blocked_by) if target}
        if targets:
            rows = await self._session.execute(
                select(IntakeRow.current_url, IntakeRow.source).where(
                    IntakeRow.repository == repository, IntakeRow.current_url.in_(targets)
                )
            )
            sources.update(rows.all())
        return sources

    async def _replay_sources(
        self,
        repository: str,
        tracker: str,
        items: list[TrackerItem],
        references: dict[_IssueRef, None],
    ) -> dict[str, str] | None:
        """Reuse unchanged identities in one read. All mutations use the regular binding path."""
        admitted = {
            _IssueRef(item.namespace, item.external_id, item.url)
            for item in items
            if item.external_id
        }
        observed = admitted.union(references)
        urls = {ref.url for ref in observed}
        targets = {target for item in items for target in (item.parent, *item.blocked_by) if target}
        if not targets.issubset(urls):
            return None
        addresses = any_(bindparam("addresses", list(urls), type_=ARRAY(Text)))
        rows = await self._session.scalars(
            select(IntakeRow).where(
                IntakeRow.repository == repository,
                or_(IntakeRow.current_url == addresses, IntakeRow.source == addresses),
            )
        )
        known = set()
        eligible = set()
        for row in rows:
            # An alias may collide with a different source. Preserve the conflict checks
            # and URL precedence of the normal path whenever an alias is involved.
            if row.source != row.current_url or row.tracker != tracker or not row.external_id:
                return None
            ref = _IssueRef(row.namespace, row.external_id, row.source)
            known.add(ref)
            if not row.reference_only:
                eligible.add(ref)
        if observed <= known and admitted <= eligible:
            return {url: url for url in urls}
        return None

    async def _bind_issue(
        self,
        repository: str,
        tracker: str,
        issue: _IssueRef,
        now: datetime,
        *,
        reference: bool,
    ) -> str:
        namespace, external_id, url = issue
        # A generic prepared plan needs the literal predicate to use the partial identity index.
        identity = and_(
            IntakeRow.external_id != literal_column("''"),
            IntakeRow.tracker == tracker,
            IntakeRow.namespace == namespace,
            IntakeRow.external_id == external_id,
        )
        rows = list(
            await self._session.scalars(
                select(IntakeRow).where(
                    IntakeRow.repository == repository,
                    or_(identity, IntakeRow.source == url, IntakeRow.current_url == url),
                )
            )
        )
        if not rows:
            await self.reserve_intake(repository, url, tracker, now)
            row = await self._session.get_one(IntakeRow, (repository, url))
            row.reference_only = reference
        else:
            row = rows[0]
        if (
            len(rows) > 1
            or row.tracker != tracker
            or (row.external_id and (row.namespace, row.external_id) != (namespace, external_id))
        ):
            raise ConflictError(f"Ambiguous {tracker} intake identity for {url}")
        row.namespace = namespace
        row.external_id = external_id
        if not reference:
            row.reference_only = False
        if not reference or not row.current_url:
            row.current_url = url
        await self._session.flush()
        return row.source

    async def source_url(self, repository: str, source: str) -> str:
        """Current external URL for a ticket source, falling back to its original value."""
        current = await self._session.scalar(
            select(IntakeRow.current_url).where(
                IntakeRow.repository == repository, IntakeRow.source == source
            )
        )
        return current or source

    async def pending_intake(self, repository: str) -> dict[str, str]:
        """The admitted sources whose intake has no completed receipt, by tracker."""
        rows = await self._session.execute(
            select(IntakeRow.source, IntakeRow.tracker).where(
                IntakeRow.repository == repository,
                IntakeRow.ticket_id == "",
                ~IntakeRow.reference_only,
            )
        )
        return dict(rows.all())

    async def reserve_intake(
        self, repository: str, source: str, tracker: str, now: datetime
    ) -> None:
        """Persist admission before creating a ticket in the other module."""
        await self._session.execute(
            pg_insert(IntakeRow)
            .values(
                repository=repository, source=source, tracker=tracker, ticket_id="", imported_at=now
            )
            .on_conflict_do_update(
                index_elements=[IntakeRow.repository, IntakeRow.source],
                set_={"reference_only": False},
                where=IntakeRow.reference_only.is_(True),
            )
        )

    async def record_intake(
        self, repository: str, source: str, tracker: str, ticket: str, now: datetime
    ) -> bool:
        """Complete an intent, preserving any receipt already written for the source."""
        done = await self._session.execute(
            pg_insert(IntakeRow)
            .values(
                repository=repository,
                source=source,
                tracker=tracker,
                ticket_id=ticket,
                imported_at=now,
            )
            .on_conflict_do_update(
                index_elements=[IntakeRow.repository, IntakeRow.source],
                set_={"ticket_id": ticket, "imported_at": now},
                where=IntakeRow.ticket_id == "",
            )
            .returning(IntakeRow.source)
        )
        return done.scalar_one_or_none() is not None

"""Ticket filing lookups and owner resolution of a tracker source under the write lock."""

import re
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.platform.errors import ConflictError
from code_factory.tickets.models import TicketSource
from code_factory.tickets.rules import ticket_id
from code_factory.tickets.tables import BOARD_ORDER, VISIBLE, TicketActivityRow, TicketRow

_JIRA = re.compile(r"(?:https?://[^/?#]+/browse/)?([A-Z][A-Z0-9_]*-\d+)/?(?:[?#].*)?", re.ASCII)


class SourceQueries:
    """Keep the unique source reservation until a replacement is explicitly confirmed."""

    _session: AsyncSession

    async def filed_sources(self, repositories: Sequence[str], prefix: str) -> list[TicketSource]:
        """The same order and visibility as a default ticket list, with a literal prefix."""
        t = TicketRow
        rows = await self._session.execute(
            select(t.number, t.repository, t.source, t.merged)
            .where(
                VISIBLE,
                t.archived.is_(False),
                t.repository.in_(repositories),
                t.source.startswith(prefix, autoescape=True),
            )
            .order_by(*BOARD_ORDER)
        )
        return [
            TicketSource(id=ticket_id(n), repository=repo, source=source, merged=merged)
            for n, repo, source, merged in rows
        ]

    async def tracker_owner(self, repository: str, source: str) -> TicketRow | None:
        """Lock the current owner, preferring a live ticket over an old alias."""
        match = _JIRA.fullmatch(source)
        exact = TicketRow.source == source
        if match:
            key = match[1]
            if source == key:
                exact = exact | TicketRow.source.regexp_match(
                    rf"^https?://[^/?#]+/browse/{key}([/?#]|$)"
                )
            else:
                url = source.split("?", maxsplit=1)[0].split("#", maxsplit=1)[0].rstrip("/")
                exact = TicketRow.source.in_([source, url, key])
        rows = await self._session.scalars(
            select(TicketRow)
            .where(TicketRow.repository == repository, exact)
            .order_by(TicketRow.trashed, TicketRow.number.desc())
            .with_for_update()
        )
        return rows.first()

    async def release_source(self, row: TicketRow, now: datetime, by: str) -> None:
        """Keep the old source in history before freeing its unique reservation."""
        self._session.add(
            TicketActivityRow(
                ticket_number=row.number,
                at=now,
                kind="source.released",
                by=by,
                data={"source": row.source},
            )
        )
        row.source = ""
        await self._session.flush()

    async def transfer_receipt(
        self, repository: str, source: str, previous: int, replacement: int
    ) -> None:
        """Reassign a matching receipt without touching provider identity or poll state."""
        # The receipt is also the poller's deduplication key. Never remove or recreate it.
        params = {
            "repo": repository,
            "source": source,
            "old": ticket_id(previous),
            "new": ticket_id(replacement),
        }
        result = await self._session.execute(
            text(
                "UPDATE delivery_intake SET ticket_id=:new WHERE repository=:repo "
                "AND source=:source AND ticket_id IN (:old, '') RETURNING ticket_id"
            ),
            params,
        )
        if result.first() is None and await self._session.scalar(
            text("SELECT 1 FROM delivery_intake WHERE repository=:repo AND source=:source"), params
        ):
            raise ConflictError("The tracker mapping changed. Check the issue before retrying.")

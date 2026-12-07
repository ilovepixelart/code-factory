"""Queries over the memory table. Every method runs in the session it is given."""

from typing import Any

from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.memory.models import MemoryFilter
from code_factory.memory.tables import MemoryEntryRow
from code_factory.platform.db import lock_until_commit

_MEMORY_ORDER = (MemoryEntryRow.written_on, MemoryEntryRow.name, MemoryEntryRow.repository)


class MemoryRepository:
    """A repository's memory entries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, values: dict[str, Any]) -> MemoryEntryRow:
        """Insert an entry."""
        row = MemoryEntryRow(**values)
        self._session.add(row)
        await self._session.flush()
        return row

    async def flush(self) -> None:
        """Write the pending changes, so a query in the same unit of work reads them."""
        await self._session.flush()

    async def remove(self, row: MemoryEntryRow) -> None:
        """Delete an entry's row."""
        await self._session.delete(row)
        await self._session.flush()

    async def find(
        self, repository: str, name: str, *, for_update: bool = False
    ) -> MemoryEntryRow | None:
        """The entry `name` of `repository`, locked against concurrent writers when asked."""
        query = select(MemoryEntryRow).where(
            MemoryEntryRow.repository == repository, MemoryEntryRow.name == name
        )
        if for_update:
            query = query.with_for_update()
        return await self._session.scalar(query)

    async def lock_additions(self, repository: str) -> None:
        """Hold the repository's additions to one writer until the transaction ends."""
        await lock_until_commit(self._session, f"memory:{repository}")

    async def names(self, repository: str) -> set[str]:
        """Every name taken in the repository, retired entries included."""
        rows = await self._session.scalars(
            select(MemoryEntryRow.name).where(MemoryEntryRow.repository == repository)
        )
        return set(rows)

    async def select(self, where: MemoryFilter) -> list[MemoryEntryRow]:
        """The entries of the filter's repository and kinds, oldest first (day, name, repository).

        The status is the caller's to apply: it is read from three columns.
        """
        query = self._filtered(where).order_by(*_MEMORY_ORDER)
        return list(await self._session.scalars(query))

    @staticmethod
    def _filtered(where: MemoryFilter) -> Select[MemoryEntryRow]:
        query = select(MemoryEntryRow)
        if where.repository is not None:
            query = query.where(MemoryEntryRow.repository == where.repository)
        if where.kinds is not None:
            query = query.where(MemoryEntryRow.kind.in_(where.kinds))
        return query

    async def search_page(
        self, text: str, where: MemoryFilter, limit: int, cursor: str | None
    ) -> list[MemoryEntryRow]:
        """Limit after filtering. Include the cursor so the caller can reject stale cursors."""
        row = MemoryEntryRow
        query = self._filtered(where)
        if where.status == "retired":
            query = query.where(row.retired != "")
        else:
            query = query.where(row.retired == "", row.proposed.is_(where.status == "proposed"))
        if "\x00" in text or (cursor is not None and "\x00" in cursor):
            return []
        # PostgreSQL's built-in Unicode collation applies full, locale-independent lowercase.
        haystack = func.lower(
            (row.name + " " + row.statement + " " + row.why).collate("pg_unicode_fast")
        )
        for word in text.lower().split():
            query = query.where(func.strpos(haystack, word) > 0)
        if cursor is not None:
            anchor = (
                query.with_only_columns(*_MEMORY_ORDER)
                .where(row.repository + ":" + row.name == cursor)
                .order_by(*_MEMORY_ORDER)
                .limit(1)
                .correlate(None)
            )
            query = query.where(tuple_(*_MEMORY_ORDER) >= anchor.scalar_subquery())
        query = query.order_by(*_MEMORY_ORDER).limit(limit + 1 + (cursor is not None))
        return list(await self._session.scalars(query))

    async def count_proposed_by(self, subject: str) -> int:
        """How many entries `subject` proposed."""
        count = await self._session.scalar(
            select(func.count())
            .select_from(MemoryEntryRow)
            .where(MemoryEntryRow.proposed_by == subject)
        )
        return count or 0

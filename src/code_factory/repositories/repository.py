"""Queries over the repositories table. Every method runs in the session it is given."""

from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.repositories.tables import RepositoryRow


class RepositoryStore:
    """The tracked repositories."""

    def __init__(self, session: AsyncSession, factory_id: str = "") -> None:
        self._session = session
        self._factory_id = factory_id

    async def add(self, name: str, path: str) -> RepositoryRow:
        """The repository called `name`, inserted when absent.

        One statement: a row that a concurrent untrack deletes meanwhile is inserted again
        instead of read back missing. The no-op update is what makes `RETURNING` answer the
        existing row.
        """
        result = await self._session.execute(
            insert(RepositoryRow)
            .values(factory_id=self._factory_id, name=name, path=path)
            .on_conflict_do_update(index_elements=["factory_id", "name"], set_={"name": name})
            .returning(RepositoryRow)
        )
        return result.scalar_one()

    async def find(self, name: str) -> RepositoryRow | None:
        """The repository called `name`."""
        return await self._session.scalar(
            select(RepositoryRow).where(
                RepositoryRow.factory_id == self._factory_id, RepositoryRow.name == name
            )
        )

    async def containing(self, path: Path) -> str | None:
        """Match indexed folder names and their exact roots, preferring the deepest."""
        roots = [path, *path.parents]
        return await self._session.scalar(
            select(RepositoryRow.name)
            .where(
                RepositoryRow.factory_id == self._factory_id,
                RepositoryRow.name.in_(path.parts),
                RepositoryRow.path.in_([root.as_posix() for root in roots]),
            )
            .order_by(func.length(RepositoryRow.path).desc())
            .limit(1)
        )

    async def registered_names(self) -> set[str]:
        """Names across the shared schema, without any machine's checkout paths."""
        return set(await self._session.scalars(select(RepositoryRow.name).distinct()))

    async def all(self) -> list[RepositoryRow]:
        """Every repository, ordered by name."""
        rows = await self._session.scalars(
            select(RepositoryRow)
            .where(RepositoryRow.factory_id == self._factory_id)
            .order_by(RepositoryRow.name)
        )
        return list(rows)

    async def remove(self, name: str, path: str) -> bool:
        """Delete the repository when `name` is tracked at `path`; whether a row went."""
        result = await self._session.execute(
            delete(RepositoryRow)
            .where(
                RepositoryRow.factory_id == self._factory_id,
                RepositoryRow.name == name,
                RepositoryRow.path == path,
            )
            .returning(RepositoryRow.id)
        )
        return result.first() is not None

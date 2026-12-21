"""Queries on `intake_key_grants`."""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from code_factory.platform.db import AsyncSession, UnitOfWork
from code_factory.platform.errors import ConflictError, NotFoundError
from code_factory.platform.text.git_host import GitHost
from code_factory.settings.models.problems import BoardSettings, IntakeGrant
from code_factory.settings.tables import BoardSetting, GitProvider, IntakeKeyGrant, ProjectSettings


def _grant(row: IntakeKeyGrant) -> IntakeGrant:
    return IntakeGrant(key_name=row.key_name, repository=row.repository, url=row.url)


class GrantRepository:
    """Queries on `intake_key_grants` over the session of one unit of work."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert(self, grant: IntakeGrant) -> IntakeGrant:
        """Store `grant`, replacing an earlier row of that name."""
        values = {"repository": grant.repository, "url": grant.url}
        statement = insert(IntakeKeyGrant).values(key_name=grant.key_name, **values)
        row = await self._session.scalar(
            statement.on_conflict_do_update(
                index_elements=[IntakeKeyGrant.key_name],
                set_={**values, "granted_at": statement.excluded.granted_at},
            ).returning(IntakeKeyGrant)
        )
        assert row is not None  # noqa: S101  # an upsert always returns its row
        return _grant(row)

    async def get(self, key_name: str) -> IntakeGrant | None:
        """The grant of the key, if any."""
        row = await self._session.get(IntakeKeyGrant, key_name)
        return None if row is None else _grant(row)

    async def get_many(self, key_names: list[str]) -> dict[str, IntakeGrant]:
        """The grants of the keys that have one, by name."""
        rows = await self._session.scalars(
            select(IntakeKeyGrant).where(IntakeKeyGrant.key_name.in_(key_names))
        )
        return {row.key_name: _grant(row) for row in rows}

    async def delete(self, key_name: str) -> bool:
        """Delete the grant; whether there was one."""
        deleted = await self._session.scalar(
            delete(IntakeKeyGrant)
            .where(IntakeKeyGrant.key_name == key_name)
            .returning(IntakeKeyGrant.key_name)
        )
        return deleted is not None

    async def list_all(self) -> list[IntakeGrant]:
        """Every grant, ordered by key name."""
        rows = await self._session.scalars(select(IntakeKeyGrant).order_by(IntakeKeyGrant.key_name))
        return [_grant(row) for row in rows]


class BoardSettingsRepository:
    """Queries on `board_settings` over the session of one unit of work."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def read(self) -> BoardSettings:
        """Every key that has a row; the others read None."""
        rows = await self._session.scalars(select(BoardSetting))
        return BoardSettings(**{row.key: row.value for row in rows})

    async def write(self, key: str, value: int | None) -> None:
        """Set `key` to `value`, or clear it when `value` is None."""
        if value is None:
            await self._session.execute(delete(BoardSetting).where(BoardSetting.key == key))
            return
        statement = insert(BoardSetting).values(key=key, value=value)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[BoardSetting.key], set_={"value": statement.excluded.value}
            )
        )


@dataclass(frozen=True)
class Provider:
    """One account on a hosted Git service."""

    id: str
    host: GitHost
    namespace: str
    credential: str


@dataclass(frozen=True)
class Project:
    """The effective settings source of a checkout."""

    config: str | None = None
    revision: int = 0
    provider: str | None = None
    origin: str | None = None
    allow_override: bool = False


class Projects:
    """Factory-local provider and project persistence."""

    def __init__(self, uow: UnitOfWork, factory_id: str) -> None:
        self.uow = uow
        self.factory = factory_id

    async def providers(self) -> list[Provider]:
        """List configured Git providers on this Factory."""
        async with self.uow() as session:
            rows = await session.scalars(
                select(GitProvider)
                .where(GitProvider.factory_id == self.factory)
                .order_by(GitProvider.namespace)
            )
            return [Provider(r.id, GitHost(r.host), r.namespace, r.credential) for r in rows]

    async def provider(self, identity: str) -> Provider:
        """Require a connection on this Factory."""
        for item in await self.providers():
            if item.id == identity:
                return item
        raise NotFoundError("Unknown Git provider")

    async def connect(self, item: Provider, previous: Provider | None) -> None:
        """Use a new account for token rotation and swap only the expected reference."""
        async with self.uow() as session:
            if previous is not None:
                row = await session.get(GitProvider, (self.factory, item.id), with_for_update=True)
                if row is None or row.credential != previous.credential:
                    raise ConflictError("This provider changed. Reload and try again.")
                row.credential = item.credential
                return
            created = await session.scalar(
                insert(GitProvider)
                .values(
                    factory_id=self.factory,
                    id=item.id,
                    host=item.host.value,
                    namespace=item.namespace,
                    credential=item.credential,
                )
                .on_conflict_do_nothing()
                .returning(GitProvider.id)
            )
            if created is None:
                raise ConflictError("This account is already configured. Update its token instead.")

    async def read(self, root: Path) -> Project:
        """Return the checkout settings or the legacy state."""
        async with self.uow() as session:
            row = await session.get(ProjectSettings, (self.factory, str(root)))
            return (
                Project(row.config, row.revision, row.provider, row.origin, row.allow_override)
                if row
                else Project()
            )

    def initialize(self, session: AsyncSession, root: Path, provider: str, origin: str) -> None:
        """Attach database defaults in the registration transaction."""
        session.add(
            ProjectSettings(
                factory_id=self.factory,
                root=str(root),
                provider=provider,
                origin=origin,
                config="",
                revision=1,
            )
        )

    async def save(self, root: Path, text: str, revision: int, *, allow_override: bool) -> None:
        """Compare and advance a revision under a row lock."""
        async with self.uow() as session:
            if revision == 0:
                await session.execute(
                    insert(ProjectSettings)
                    .values(factory_id=self.factory, root=str(root))
                    .on_conflict_do_nothing()
                )
            row = await session.get(
                ProjectSettings, (self.factory, str(root)), with_for_update=True
            )
            if row is None or row.revision != revision:
                raise ConflictError("Repository settings changed. Reopen the editor before saving.")
            row.allow_override = allow_override
            row.config = text
            row.revision += 1

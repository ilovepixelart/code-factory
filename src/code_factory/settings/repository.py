"""Persistence of grants, board settings, repository settings and Git providers."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import batched
from pathlib import Path

from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert

from code_factory.platform.db import AsyncSession, UnitOfWork, lock_until_commit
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
    origins: tuple[str, ...] = ()


def _provider(row: GitProvider, origins: tuple[str, ...]) -> Provider:
    return Provider(row.id, GitHost(row.host), row.namespace, row.credential, origins)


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
        """Include saved links even when a checkout is temporarily untracked."""
        async with self.uow() as session:
            records = await session.execute(
                select(GitProvider, ProjectSettings.provider, ProjectSettings.origin)
                .outerjoin(
                    ProjectSettings,
                    and_(
                        GitProvider.factory_id == ProjectSettings.factory_id,
                        GitProvider.id == ProjectSettings.provider,
                    ),
                )
                .where(GitProvider.factory_id == self.factory)
                .order_by(GitProvider.namespace, ProjectSettings.root)
            )
            origins: defaultdict[GitProvider, list[str]] = defaultdict(list)
            for row, linked, origin in records:
                links = origins[row]
                if linked is not None:
                    links.append(origin or "")
            return [_provider(row, tuple(links)) for row, links in origins.items()]

    async def checkout_links(self) -> dict[str, str]:
        """Managed roots on this Factory, including preserved settings for untracked clones."""
        async with self.uow() as session:
            rows = await session.execute(
                select(ProjectSettings.root, ProjectSettings.provider).where(
                    ProjectSettings.factory_id == self.factory,
                    ProjectSettings.provider.is_not(None),
                )
            )
            return {root: provider for root, provider in rows if provider is not None}

    async def provider(self, identity: str, *, include_links: bool = True) -> Provider:
        """Require a connection on this Factory."""
        async with self.uow() as session:
            row = await session.get(GitProvider, (self.factory, identity))
            if row is None:
                raise NotFoundError("Unknown Git provider")
            links = await self._links(session, identity) if include_links else ()
            return _provider(row, links)

    async def _links(self, session: AsyncSession, identity: str) -> tuple[str, ...]:
        rows = await session.scalars(
            select(ProjectSettings.origin)
            .where(ProjectSettings.factory_id == self.factory, ProjectSettings.provider == identity)
            .order_by(ProjectSettings.root)
        )
        return tuple(origin or "" for origin in rows)

    async def _lock(self, session: AsyncSession, expected: Provider) -> GitProvider:
        """Serialize registration and edits after catalog and Git calls finish."""
        row = await session.get(GitProvider, (self.factory, expected.id), with_for_update=True)
        if row is None or (row.host, row.namespace, row.credential) != (
            expected.host.value,
            expected.namespace,
            expected.credential,
        ):
            raise ConflictError("This provider changed. Reopen the editor and try again.")
        return row

    async def _reserve_account(self, session: AsyncSession, item: Provider) -> None:
        # Inserts and destination changes compete in the same case-insensitive namespace.
        await lock_until_commit(session, f"git-providers:{self.factory}")
        duplicate = await session.scalar(
            select(GitProvider.id).where(
                GitProvider.factory_id == self.factory,
                GitProvider.host == item.host.value,
                func.lower(GitProvider.namespace) == item.namespace.lower(),
                GitProvider.id != item.id,
            )
        )
        if duplicate is not None:
            raise ConflictError("This account is already configured. Edit its provider instead.")

    async def connect(self, item: Provider, previous: Provider | None) -> None:
        """Commit verified changes only if the account and its links still match."""
        changed = previous is None or (previous.host, previous.namespace) != (
            item.host,
            item.namespace,
        )
        async with self.uow() as session:
            if changed:
                await self._reserve_account(session, item)
            if previous is None:
                row = GitProvider(factory_id=self.factory, id=item.id)
                session.add(row)
            else:
                row = await self._lock(session, previous)
                if await self._links(session, previous.id) != previous.origins:
                    raise ConflictError("Linked repositories changed. Reopen the editor.")
                if previous.origins and changed:
                    raise ConflictError(
                        "This provider has linked repositories. Add another provider instead."
                    )
            row.host = item.host.value
            row.namespace = item.namespace
            row.credential = item.credential

    async def read(self, root: Path) -> Project:
        """Return the checkout settings or the legacy state."""
        return (await self.read_many([root])).get(root, Project())

    async def read_many(self, roots: list[Path]) -> dict[Path, Project]:
        """Release each bounded database read before resolving overrides on disk."""
        found = {}
        for group in batched(roots, 64, strict=False):
            async with self.uow() as session:
                rows = await session.scalars(
                    select(ProjectSettings).where(
                        ProjectSettings.factory_id == self.factory,
                        ProjectSettings.root.in_([str(root) for root in group]),
                    )
                )
                for row in rows:
                    found[Path(row.root)] = Project(
                        row.config, row.revision, row.provider, row.origin, row.allow_override
                    )
        return found

    async def initialize(
        self, session: AsyncSession, root: Path, provider: Provider, origin: str
    ) -> None:
        """Attach database defaults in the registration transaction."""
        await self._lock(session, provider)
        session.add(
            ProjectSettings(
                factory_id=self.factory,
                root=str(root),
                provider=provider.id,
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

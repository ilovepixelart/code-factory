"""Bind a shared database installation name to the stable identity in its local state folder."""

import asyncio
import os
import tempfile
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, suppress
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.platform.config import Settings
from code_factory.platform.db.tables import FactoryInstallation
from code_factory.platform.errors import SettingsError


def _local_identity(folder: Path) -> UUID:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "installation-id"
    try:
        value = path.read_text(encoding="ascii")
    except FileNotFoundError:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as draft:
            draft.write(uuid4().hex.encode("ascii"))
        try:
            with suppress(FileExistsError):
                os.link(draft.name, path)
        finally:
            Path(draft.name).unlink(missing_ok=True)
        value = path.read_text(encoding="ascii")
    try:
        return UUID(value.strip())
    except ValueError as error:
        raise SettingsError(f"invalid Factory identity in {path}") from error


async def check_installation(
    settings: Settings, uow: Callable[[], AbstractAsyncContextManager[AsyncSession]]
) -> None:
    """Require a unique stable name for each state folder on a shared database."""
    name = settings.factory_id
    async with uow() as session:
        if not name:
            if await session.scalar(select(FactoryInstallation.name).limit(1)) is not None:
                raise SettingsError("set CODE_FACTORY_FACTORY_ID for this shared database")
            return
        identity = await asyncio.to_thread(_local_identity, settings.state_dir)
        await session.execute(
            insert(FactoryInstallation)
            .values(name=name, identity=identity)
            .on_conflict_do_nothing()
        )
        owner = await session.scalar(
            select(FactoryInstallation.identity).where(FactoryInstallation.name == name)
        )
        if owner is None:
            raise SettingsError(
                "this state folder is already registered under another Factory name"
            )
        if owner != identity:
            raise SettingsError(
                f"Factory {name} is already registered with a different state folder"
            )

"""Resolve a checkout through the directory adapter wired into the Git service."""

from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.app import _Directory
from code_factory.platform.errors import NotFoundError
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService


async def test_directory_returns_only_the_deepest_matching_repository(
    repositories: RepositoryService, connection: AsyncConnection
) -> None:
    services = Services()
    services.add(RepositoryService, repositories)
    directory = _Directory(services)
    parent = Path("/work/sample")
    child = parent / "nested"
    for path in (parent, child, *(Path(f"/other/project-{i}") for i in range(32))):
        await repositories.track(path)

    counts = []

    def record(_conn: object, cursor: DBAPICursor, statement: str, *_rest: object) -> None:
        if statement.lstrip().startswith("SELECT"):
            counts.append(cursor.rowcount)

    event.listen(connection.sync_connection, "after_cursor_execute", record)
    try:
        assert await directory.by_path(child / "src") == "nested"
        assert await directory.by_path(child) == "nested"
        assert await directory.by_path(parent / "nested-other") == "sample"
        with pytest.raises(NotFoundError, match="not inside a tracked repository"):
            await directory.by_path(Path("/other/sample/nested"))
    finally:
        event.remove(connection.sync_connection, "after_cursor_execute", record)
    assert counts == [1, 1, 1, 0]

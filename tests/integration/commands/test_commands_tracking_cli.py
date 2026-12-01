"""Track and untrack through the CLI handlers with a real linked checkout."""

from argparse import Namespace
from pathlib import Path

import pytest
from fastapi import FastAPI

from code_factory.commands.cli import commands
from code_factory.platform.errors import BadRequestError
from code_factory.repositories.service import RepositoryService
from git_support import commit, git


async def test_cli_tracks_and_untracks_the_main_checkout_from_a_worktree(
    app: FastAPI, tmp_path: Path
) -> None:
    root = tmp_path / "shop"
    root.mkdir()
    git(root, "init", "-q")
    commit(root, "Start")
    linked = tmp_path / "linked"
    git(root, "worktree", "add", "-q", linked.as_posix())
    subdir = linked / "source"
    subdir.mkdir()
    services = app.state.services
    track, untrack = (
        command.run_async for command in commands if command.name in {"track", "untrack"}
    )
    assert track is not None
    assert untrack is not None
    assert await track(Namespace(path=subdir), services) == 0
    repositories = services.get(RepositoryService)
    assert await repositories.get("shop") == root.resolve()
    assert await untrack(Namespace(path=linked), services) == 0
    assert await repositories.list() == []


async def test_cli_refuses_to_track_a_non_repository(app: FastAPI, tmp_path: Path) -> None:
    track = next(command.run_async for command in commands if command.name == "track")
    assert track is not None
    with pytest.raises(BadRequestError, match="not a git repository"):
        await track(Namespace(path=tmp_path), app.state.services)


async def test_cli_untracks_an_exact_registration_after_the_checkout_is_removed(
    app: FastAPI, tmp_path: Path
) -> None:
    root = tmp_path / "gone"
    root.mkdir()
    services = app.state.services
    repositories = services.get(RepositoryService)
    await repositories.track(root)
    root.rmdir()
    untrack = next(command.run_async for command in commands if command.name == "untrack")
    assert untrack is not None
    assert await untrack(Namespace(path=root), services) == 0
    assert await repositories.list() == []

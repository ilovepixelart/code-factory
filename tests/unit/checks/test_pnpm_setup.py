"""An interrupted install retains downloads without linking the agent to another ticket."""

import asyncio
import shlex
from pathlib import Path

import pytest

from code_factory.checks.adapters.pnpm import setup_store
from code_factory.checks.adapters.seed import seed_path, setup_command


def _store(command: str) -> Path:
    tokens = shlex.split(command)
    store = Path(tokens[1].split("=", 1)[1])
    assert tokens[2] == f"npm_config_store_dir={store};"
    return store


async def test_no_lockfile_leaves_command_alone(tmp_path: Path) -> None:
    async with setup_store(tmp_path, "CF-1", tmp_path, "make") as command:
        assert command == "make"
    assert not list(tmp_path.iterdir())


async def test_retry_after_cancellation_only_reuses_its_own_downloads(tmp_path: Path) -> None:
    tree = tmp_path / "a clone's path"
    tree.mkdir()
    (tree / "pnpm-lock.yaml").touch()
    state = tmp_path / "state"
    async with setup_store(state, "CF-1", tree, "install") as command:
        store = _store(command)
        store.mkdir()
        (store / "download").write_text("warm")
    assert not store.parent.exists()

    async def interrupt() -> None:
        async with setup_store(state, "CF-1", tree, "install") as retry:
            assert (_store(retry) / "download").read_text() == "warm"
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await interrupt()
    async with setup_store(state, "CF-2", tree, "install") as other:
        assert not _store(other).exists()
    async with setup_store(state, "CF-1", tree, "install") as last:
        assert (_store(last) / "download").read_text() == "warm"


async def test_redirected_store_is_never_saved(tmp_path: Path) -> None:
    (tmp_path / "pnpm-lock.yaml").touch()
    state = tmp_path / "state"
    async with setup_store(state, "CF-1", tmp_path, "install") as command:
        _store(command).symlink_to(tmp_path)
    assert not state.exists()
    assert list(tmp_path.iterdir()) == [tmp_path / "pnpm-lock.yaml"]


async def test_offline_seed_is_scoped_by_repository_and_exact_lockfile(tmp_path: Path) -> None:

    tree, state = tmp_path / "clone", tmp_path / "state"
    tree.mkdir()
    lock = tree / "pnpm-lock.yaml"
    lock.write_text("original")
    trusted = seed_path(state, "trial", tree)
    trusted.mkdir(parents=True)
    (trusted / "package").write_text("trusted")
    async with setup_command(state, "other", tree, "install") as unrelated:
        assert unrelated == "install"
    async with setup_command(state, "trial", tree, "install") as seeded:
        assert "pnpm_config_offline=true" in seeded
        [copy] = tree.glob(".factory-offline-*/data/package")
        copy.write_text("changed")
    assert (trusted / "package").read_text() == "trusted"
    assert not copy.exists()
    lock.write_text("changed")
    async with setup_command(state, "trial", tree, "install") as different:
        assert different == "install"
    lock.unlink()
    lock.symlink_to(trusted / "package")
    async with setup_command(state, "trial", tree, "install") as linked:
        assert linked == "install"

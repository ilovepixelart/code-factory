"""Read a trusted pnpm seed without sharing writable files with the installer."""

import hashlib
import shlex
import shutil
import tempfile
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio

from code_factory.checks.adapters import cache, pnpm


def seed_path(state: Path, repository: str, tree: Path) -> Path:
    """A seed belongs to one registered name and the exact bytes of its root lockfile."""
    group = hashlib.sha256(repository.encode()).hexdigest()
    with (tree / "pnpm-lock.yaml").open("rb") as lock:
        digest = hashlib.file_digest(lock, "sha256").hexdigest()
    return state / "pnpm-seeds" / group / digest


def _copy(state: Path, repository: str, tree: Path) -> Path | None:
    lock = tree / "pnpm-lock.yaml"
    if not (state / "pnpm-seeds").is_dir() or lock.is_symlink() or not lock.is_file():
        return None
    seed = seed_path(state, repository, tree)
    if not cache.real_folders(state, seed) or not seed.is_dir():
        return None
    scratch = Path(tempfile.mkdtemp(prefix=".factory-offline-", dir=tree))
    try:
        shutil.copytree(seed, scratch / "data", symlinks=True)
    except OSError:
        cache.discard(tree, scratch)
        raise
    return scratch


@asynccontextmanager
async def setup_command(  # noqa: PLR0913  # ticket and snapshot caches are mutually exclusive
    state: Path,
    repository: str,
    tree: Path,
    command: str,
    *,
    ticket: str = "",
    store: Path | None = None,
) -> AsyncGenerator[str]:
    """Agent, snapshot and main setups all use the same offline inputs when available."""
    scratch = await anyio.to_thread.run_sync(
        _copy, state, repository, tree, limiter=cache.CACHE_LIMITER
    )
    if scratch is None:
        if ticket:
            async with pnpm.setup_store(state, ticket, tree, command) as configured:
                yield configured
        else:
            yield command if store is None else pnpm.with_store(command, store)
        return
    try:
        data = scratch / "data"
        metadata = shlex.quote(str(data / "metadata"))
        yield (
            f"export pnpm_config_cache_dir={metadata} npm_config_cache_dir={metadata}; "
            "export pnpm_config_offline=true npm_config_offline=true; "
            + pnpm.with_store(command, data / "store")
        )
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(
                cache.discard, tree, scratch, limiter=cache.CACHE_LIMITER
            )

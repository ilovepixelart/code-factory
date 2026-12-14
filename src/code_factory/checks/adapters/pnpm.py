"""A private, movable pnpm store for each ticket's agent setup and verification."""

import shlex
import tempfile
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio

from code_factory.checks.adapters import cache
from code_factory.checks.rules import cache_key


def with_store(command: str, store: Path) -> str:
    """Support older npm-compatible clients and pnpm's own configuration namespace."""
    path = shlex.quote(str(store))
    return (
        f"export pnpm_config_store_dir={path} npm_config_store_dir={path}; "
        "export pnpm_config_package_import_method=copy npm_config_package_import_method=copy; "
        + command
    )


def _prepare(tree: Path) -> Path | None:
    if not (tree / "pnpm-lock.yaml").is_file():
        return None
    return Path(tempfile.mkdtemp(prefix=".factory-pnpm-", dir=tree))


@asynccontextmanager
async def setup_store(state: Path, ticket: str, tree: Path, command: str) -> AsyncGenerator[str]:
    """Keep downloads even if setup failed. Never adopt into a repository-controlled path."""
    scratch = await anyio.to_thread.run_sync(_prepare, tree)
    if scratch is None:
        yield command
        return
    args = (state, cache_key(ticket), "pnpm-store", tree, scratch / "store")
    try:
        await anyio.to_thread.run_sync(cache.adopt, *args, limiter=cache.CACHE_LIMITER)
        yield with_store(command, scratch / "store")
    finally:
        with anyio.CancelScope(shield=True):
            try:
                await anyio.to_thread.run_sync(cache.keep, *args, limiter=cache.CACHE_LIMITER)
            finally:
                await anyio.to_thread.run_sync(
                    cache.discard, tree, scratch, limiter=cache.CACHE_LIMITER
                )

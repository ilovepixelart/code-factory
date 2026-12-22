"""Cancellation-safe shutdown shared by processes and filesystem observers."""

import asyncio
from collections.abc import Coroutine
from contextlib import suppress
from typing import Any

import anyio


async def finish_cleanup(cleanup: Coroutine[Any, Any, None]) -> None:
    """Wait for owned cleanup even if the caller is cancelled again during it."""
    with anyio.CancelScope(shield=True):
        task = asyncio.create_task(cleanup)
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # Keep the first cancellation and wait through any further stop requests.
            while not task.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.shield(task)
            task.result()
            raise

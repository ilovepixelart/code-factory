"""Separate a scheduler step's deadline from a bounded, nested setup command."""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

_step: ContextVar[asyncio.Timeout | None] = ContextVar("dispatch_timeout", default=None)


@asynccontextmanager
async def dispatch_timeout(seconds: float) -> AsyncGenerator[None]:
    """Bound queue work while allowing setup to charge its own clock."""
    async with asyncio.timeout(seconds) as deadline:
        with _step.set(deadline):
            yield


@contextmanager
def setup_time(seconds: float) -> Generator[None]:
    """Allow up to the command limit, then return any unused allowance to the scheduler."""
    deadline = _step.get()
    end = deadline.when() if deadline is not None else None
    if end is None or deadline is None or deadline.expired():
        yield
        return
    loop = asyncio.get_running_loop()
    started = loop.time()
    deadline.reschedule(end + seconds)
    try:
        yield
    finally:
        if not deadline.expired() and deadline.when() is not None:
            deadline.reschedule(end + min(seconds, loop.time() - started))

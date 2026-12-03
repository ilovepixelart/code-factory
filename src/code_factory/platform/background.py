"""Background work owned by the application lifespan.

Every task lives in one `asyncio.TaskGroup`, which keeps a strong reference to it (the event loop
holds only weak ones) and is awaited before the lifespan ends. Leaving the block cancels what is
still running; a task that fails is logged and does not take its siblings or the app down.

A `BackgroundTasks` exists from the moment the resources are built, so a service can hold it, but
it starts work only between `run()` entering and leaving (`platform.runtime.running`).
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

logger = logging.getLogger(__name__)


type PassObserver = Callable[[tuple[str, ...]], None]


@dataclass(frozen=True)
class WorkerStatus:
    """The process-local activity of one lifespan task."""

    name: str
    state: Literal["not_started", "running", "stopped"] = "not_started"
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_failure: tuple[str, ...] = ()


class BackgroundTasks:
    """Starts named tasks inside the owning task group."""

    def __init__(self) -> None:
        self._lifespan = asyncio.Lock()
        self._group: asyncio.TaskGroup | None = None
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self.on_status: Callable[[str], None] = lambda _: None
        self._statuses: dict[str, WorkerStatus] = {}

    def status(self, name: str) -> WorkerStatus:
        """Read the named worker without starting it."""
        return self._statuses.get(name, WorkerStatus(name=name))

    def report(self, name: str) -> PassObserver:
        """Return the recorder a scheduled worker calls after each attempted pass."""

        def completed(failure: tuple[str, ...]) -> None:
            now = datetime.now(UTC)
            current = self._statuses[name]
            self._statuses[name] = (
                replace(current, last_failure_at=now, last_failure=failure)
                if failure
                else replace(current, last_success_at=now)
            )

            self.on_status(name)

        return completed

    @property
    def names(self) -> list[str]:
        """Names of the tasks that are still running."""
        return [name for name, task in self._tasks.items() if not task.done()]

    def start(self, name: str, work: Callable[[], Coroutine[Any, Any, None]]) -> asyncio.Task[None]:
        """Run `work()` as a task named `name`.

        A loop that must survive one failed pass catches inside itself; an exception that reaches
        here ends only this task and is logged. A name identifies a task for `names` and
        shutdown, so starting one whose task still runs raises `ValueError`.
        """
        if self._group is None:
            msg = f"cannot start background task {name}: the application is not running"
            raise RuntimeError(msg)
        if name in self.names:
            msg = f"background task {name} is already running"
            raise ValueError(msg)
        self._statuses[name] = replace(
            self.status(name), state="running", started_at=datetime.now(UTC), stopped_at=None
        )
        task = self._group.create_task(self._supervise(name, work), name=name)
        self._tasks[name] = task
        self.on_status(name)
        task.add_done_callback(lambda finished: self._stopped(name, finished))
        return task

    def _stopped(self, name: str, task: asyncio.Task[None]) -> None:
        if self._tasks[name] is task:
            self._statuses[name] = replace(
                self._statuses[name], state="stopped", stopped_at=datetime.now(UTC)
            )

            self.on_status(name)

    def cancel_all(self) -> None:
        """Ask every running task to stop."""
        for task in self._tasks.values():
            task.cancel()

    @asynccontextmanager
    async def run(self) -> AsyncGenerator[None]:
        """Accept tasks inside the block; on exit cancel them and wait until they have finished."""
        if self._lifespan.locked():
            msg = "background tasks are already running"
            raise RuntimeError(msg)
        async with self._lifespan, asyncio.TaskGroup() as group:
            self._group = group
            try:
                yield
            finally:
                self.cancel_all()
                self._group = None

    async def _supervise(self, name: str, work: Callable[[], Coroutine[Any, Any, None]]) -> None:
        try:
            await work()
        except Exception as error:
            self.report(name)((type(error).__name__,))
            logger.exception("background task %s failed", name)


@asynccontextmanager
async def background_tasks() -> AsyncGenerator[BackgroundTasks]:
    """Yield a running registry of its own, for code that has no `Resources`."""
    tasks = BackgroundTasks()
    async with tasks.run():
        yield tasks

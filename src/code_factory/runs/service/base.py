"""What every part of the runs service shares: the unit of work, the ports, the clock, the paths."""

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.text import masked
from code_factory.runs.adapters.processes import ProcessRegistry, Target
from code_factory.runs.models import Run, StartupEvent
from code_factory.runs.ports import RunPorts

logger = logging.getLogger(__name__)

START_SLOTS = 4  # starts in flight at once: the model probe, the files, the spawn
STOP_PREFIX = "the run could not start: "


def utc_now() -> datetime:
    """The service's default clock."""
    return datetime.now(UTC)


class ServiceBase:
    """The state of the run service's parts."""

    def __init__(  # noqa: PLR0913 -- service dependencies and installation identity
        self,
        uow: UnitOfWork,
        ports: RunPorts,
        registry: ProcessRegistry,
        *,
        state_dir: Path,
        factory_id: str = "",
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._factory_id = factory_id
        self._uow = uow
        self._ports = ports
        self._registry = registry
        self._state_dir = state_dir
        self._clock = clock
        self._startup_log: deque[StartupEvent] = deque(maxlen=100)
        self._startup_changed: Callable[[], None] | None = None
        self._startup_pending = False
        self._start_slots = asyncio.Semaphore(START_SLOTS)
        self._pass = asyncio.Lock()  # one collection pass at a time
        self._stopping: dict[str, asyncio.Lock] = {}

    @property
    def startup_log(self) -> list[StartupEvent]:
        """Newest first, without exposing the mutable buffer."""
        return list(self._startup_log)

    def bind_startup_log(self, changed: Callable[[], None]) -> None:
        """Notify signed-in tabs when the local startup log changes."""
        self._startup_changed = changed

    def manual_refusal(
        self, ticket: str, repository: str, stage: str, error: CodeFactoryError | OSError
    ) -> None:
        """Record an owner start that failed before the board could show a session."""
        reason = str(error) if isinstance(error, CodeFactoryError) else error.strerror
        reason = masked((reason or type(error).__name__).splitlines()[0][:300])
        self.record_startup(
            StartupEvent(
                at=self._clock(),
                ticket=ticket,
                repository=repository,
                stage=stage,
                source="Manual",
                reason=reason,
            )
        )
        logger.warning(
            "Manual start refused ticket=%s repository=%s stage=%s: %s",
            ticket,
            repository,
            stage,
            reason,
        )

    def record_startup(self, event: StartupEvent) -> None:
        """A scheduler pass can hold many tickets at once. Send one invalidation per turn."""
        self._startup_log.appendleft(event)
        if self._startup_changed is not None and not self._startup_pending:
            self._startup_pending = True
            asyncio.get_running_loop().call_soon(self._notify_startup)

    def _notify_startup(self) -> None:
        self._startup_pending = False
        if self._startup_changed is not None:
            self._startup_changed()

    @property
    def runs_dir(self) -> Path:
        """Where runs' logs, exit files and sandbox files are."""
        return self._state_dir / "runs"

    def local_log(self, run: Run) -> Path | None:
        """Only read progress from an active run's own file on this factory."""
        if run.factory_id != self._factory_id or run.exit_code is not None:
            return None
        if not (run.id.isascii() and run.id.isalnum()):
            return None
        expected = self.log_path(run.id)
        return expected if str(expected) == run.log else None

    def log_path(self, run_id: str) -> Path:
        """The run's log, streamed by its process."""
        return self.runs_dir / f"{run_id}.log"

    def exit_path(self, run_id: str) -> Path:
        """The exit file its wrapper writes."""
        return self.runs_dir / f"{run_id}.exit"

    def patterns_path(self, run_id: str) -> Path:
        """The patterns its wrapper redacts its output with."""
        return self.runs_dir / f"{run_id}.patterns.json"

    def exit_file_of(self, run: Run) -> Path:
        """The exit file of a recorded run, from its log's place."""
        return Path(run.log).with_suffix(".exit") if run.log else self.exit_path(run.id)

    def _target(self, run: Run) -> Target | None:
        if run.pid is None or run.factory_id != self._factory_id:
            return None
        return Target(run.pid, run.pid_started_at, self.exit_file_of(run))

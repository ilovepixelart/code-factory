"""Native directory events for server-selected files. No recursive repository scans."""

import asyncio
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import override

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.api import BaseObserver

from code_factory.platform.cleanup import finish_cleanup


def _observer() -> BaseObserver:
    if sys.platform == "darwin":
        # kqueue also observes changes in temporary directories without the FSEvents daemon.
        from watchdog.observers.kqueue import KqueueObserver  # noqa: PLC0415

        return KqueueObserver()
    return Observer()


def _stop(observer: BaseObserver) -> None:
    """Stop and reap on a worker. Watchdog's stop itself joins emitter threads."""
    if sys.platform == "darwin":
        # Each kqueue emitter holds its lock through a blocking read. Signal them together
        # before stop takes those locks in sequence, keeping the idle scan interval intact.
        for emitter in observer.emitters:
            emitter.stopped_event.set()
    observer.stop()
    if observer.ident is not None:  # startup may have failed after starting only some emitters
        observer.join()


async def _shutdown(starting: asyncio.Task[BaseObserver]) -> None:
    """Registration can still be finishing when the socket closes."""
    observer = await starting
    await asyncio.to_thread(_stop, observer)


class _Paths(FileSystemEventHandler):
    def __init__(
        self, files: set[Path], jsonl_dirs: set[Path], wake: Callable[[bool], None]
    ) -> None:
        self.files = files
        self.jsonl_dirs = jsonl_dirs
        self.wake = wake
        self.targets = {path.parent for path in files} | jsonl_dirs
        self.topology = self.targets.copy()

    def start(self) -> BaseObserver:
        observer = _observer()
        try:
            self._arm(observer)
        except BaseException:
            _stop(observer)
            raise
        return observer

    def _arm(self, observer: BaseObserver) -> None:
        roots: set[Path] = set()
        missing: set[Path] = set()
        for target in self.targets:
            path = target
            while not path.is_dir() and path != path.parent:
                self.topology.add(path)
                missing.add(path)
                path = path.parent
            roots.add(path)
        for root in roots:
            observer.schedule(self, str(root), recursive=False)
        observer.start()
        # A target can appear between choosing its ancestor and registering the watch.
        if any(path.is_dir() for path in missing):
            self.wake(True)

    @override
    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.event_type not in ("created", "deleted", "modified", "moved"):
            return
        paths = {Path(os.fsdecode(name)) for name in (event.src_path, event.dest_path) if name}
        if event.is_directory:
            if event.event_type == "modified" and sys.platform == "darwin" and self.targets & paths:
                # kqueue can coalesce an atomic rename into a change to its parent.
                self.wake(False)
            elif event.event_type != "modified" and self.topology & paths:
                self.wake(True)
        elif self.files & paths or any(
            p.parent in self.jsonl_dirs and p.suffix == ".jsonl" for p in paths
        ):
            self.wake(False)


async def watch_files(files: set[Path], jsonl_dirs: set[Path], changed: Callable[[], None]) -> None:
    """Arm before resync, then wake only on a matching file or directory transition."""
    loop = asyncio.get_running_loop()
    signal = asyncio.Event()
    rebuild = asyncio.Event()

    def mark(topology: bool) -> None:
        if topology:
            rebuild.set()
        signal.set()

    def wake(topology: bool) -> None:
        loop.call_soon_threadsafe(mark, topology)

    handler = _Paths(files, jsonl_dirs, wake)
    while handler.targets:
        rebuild.clear()
        # Shield startup so cancellation cannot strand an observer starting in a thread.
        starting = asyncio.create_task(asyncio.to_thread(handler.start))
        try:
            await asyncio.shield(starting)
            changed()
            while not rebuild.is_set():
                await signal.wait()
                signal.clear()
                if not rebuild.is_set():
                    changed()
        finally:
            await finish_cleanup(_shutdown(starting))

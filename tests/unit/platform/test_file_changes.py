import asyncio
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
from watchdog.events import DirModifiedEvent

from code_factory.platform import file_changes
from code_factory.platform.file_changes import watch_files


async def test_native_watch_follows_new_directories_and_atomic_replacement(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "session.jsonl"
    agents = tmp_path / "agents"
    changed = asyncio.Event()
    task = asyncio.create_task(watch_files({path}, {agents}, changed.set))
    try:
        await asyncio.wait_for(changed.wait(), 5)
        changed.clear()
        path.parent.mkdir()
        agents.mkdir()
        await asyncio.wait_for(changed.wait(), 5)
        changed.clear()
        temporary = path.with_suffix(".tmp")
        temporary.write_text("first")
        temporary.replace(path)
        await asyncio.wait_for(changed.wait(), 5)
        changed.clear()
        (agents / "child.jsonl").write_text("child")
        await asyncio.wait_for(changed.wait(), 5)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_new_target_during_watch_registration_rearms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "session"
    observer = Mock()
    observer.start.side_effect = target.mkdir
    monkeypatch.setattr(file_changes, "_observer", lambda: observer)
    wake = Mock()
    file_changes._Paths(set(), {target}, wake).start()
    observer.schedule.assert_called_once()
    wake.assert_called_once_with(True)


def test_kqueue_directory_change_resyncs_only_watched_parents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    monkeypatch.setattr(file_changes.sys, "platform", "darwin")
    wake = Mock()
    target = tmp_path / "nested" / "session.jsonl"
    handler = file_changes._Paths({target}, set(), wake)
    handler.on_any_event(DirModifiedEvent(str(tmp_path)))
    wake.assert_not_called()
    handler.on_any_event(DirModifiedEvent(str(target.parent)))
    wake.assert_called_once_with(False)


@pytest.mark.parametrize("stage", ["start", "stop", "join"])
async def test_repeated_cancellation_finishes_slow_watch_work_off_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    loop = asyncio.get_running_loop()
    entered, ready = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    observer = Mock(emitters=())
    monkeypatch.setattr(file_changes, "_observer", lambda: observer)

    def pause() -> None:
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(5), "the event loop could not run while the observer blocked"

    getattr(observer, stage).side_effect = pause
    task = asyncio.create_task(watch_files({tmp_path / "config.toml"}, set(), ready.set))
    try:
        if stage != "start":
            await asyncio.wait_for(ready.wait(), 5)
            task.cancel()
        await asyncio.wait_for(entered.wait(), 5)
        for _ in range(3):
            task.cancel()
            await asyncio.sleep(0)
        assert not task.done()
    finally:
        release.set()
        (outcome,) = await asyncio.gather(task, return_exceptions=True)
    assert isinstance(outcome, asyncio.CancelledError)
    assert ready.is_set() == (stage != "start")
    observer.stop.assert_called_once_with()
    observer.join.assert_called_once_with()


@pytest.mark.parametrize("stage", ["schedule", "start"])
async def test_failed_registration_cleans_up_partial_emitters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    observer = Mock(emitters=(), ident=None)
    monkeypatch.setattr(file_changes, "_observer", lambda: observer)
    getattr(observer, stage).side_effect = OSError("registration failed")
    changed = Mock()
    with pytest.raises(OSError, match="registration failed"):
        await watch_files({tmp_path / "config.toml"}, set(), changed)
    changed.assert_not_called()
    observer.stop.assert_called_once_with()
    observer.join.assert_not_called()


async def test_kqueue_signals_all_emitters_before_waiting_for_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(file_changes.sys, "platform", "darwin")
    events = [threading.Event() for _ in range(3)]
    observer = Mock(emitters=[Mock(stopped_event=event) for event in events])
    monkeypatch.setattr(file_changes, "_observer", lambda: observer)

    def check_stopped() -> None:
        assert all(event.is_set() for event in events)

    def fail_resync() -> None:
        raise RuntimeError("reader failed")

    observer.stop.side_effect = check_stopped
    with pytest.raises(RuntimeError, match="reader failed"):
        await watch_files({tmp_path / "config.toml"}, set(), fail_resync)
    observer.join.assert_called_once_with()

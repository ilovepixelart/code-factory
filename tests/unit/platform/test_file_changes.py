import asyncio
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

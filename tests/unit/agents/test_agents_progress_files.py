"""Live log progress across appends and replacements."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from code_factory.agents.adapters import files
from code_factory.agents.adapters.files import RunLogReader
from code_factory.agents.rules import progress
from code_factory.agents.rules.progress import run_progress


async def test_partial_append_rewrite_and_removal(tmp_path: Path) -> None:
    reader = RunLogReader()
    path = tmp_path / "run.log"
    turn = '{"type":"turn.completed","usage":{"output_tokens":7}}'
    call = '{"type":"item.completed","item":{"type":"file_change"}}'
    for text in (
        turn + "\n",
        turn + "\n" + call[:12],
        turn + "\n" + call,
        turn + "\n" + call + "\n" + turn + "\n",
        call + "\n" + turn + "\n" + turn + "\n" + call + "\n",
        call,
    ):
        path.write_text(text)
        actual = await reader.progress(path, None, None)
        assert actual == run_progress(text.splitlines(), None, None, actual.last_activity)
        assert actual.last_activity is not None
        assert (await reader.progress(path, 100, None)).tokens == 100
    path.unlink()
    assert await reader.progress(path, 10, None) == run_progress(None, 10, None, None)


async def test_refusals_and_message_usage_span_batches(tmp_path: Path) -> None:
    reader = RunLogReader()
    path = tmp_path / "claude.log"
    path.write_text(
        '{"type":"assistant","message":{"id":"m","usage":{"input_tokens":4},'
        '"content":[{"type":"tool_use","name":"Edit","id":"x"}]}}\n'
    )
    assert (await reader.progress(path, None, None)).changes == 1
    with path.open("a") as handle:
        handle.write(
            '{"type":"user","message":{"content":[{"type":"tool_result",'
            '"is_error":true,"tool_use_id":"x"}]}}\n'
            '{"type":"assistant","message":{"id":"m","content":[],"usage":{"input_tokens":9}}}\n'
        )
    progress = await reader.progress(path, None, None)
    assert (progress.tokens, progress.changes, progress.tool_calls) == (9, 0, 1)


async def test_cache_decodes_only_new_records_until_eviction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    original = progress.records

    def capture(lines: Sequence[str]) -> list[dict[str, Any]]:
        seen.extend(lines)
        return original(lines)

    monkeypatch.setattr(progress, "records", capture)
    monkeypatch.setattr(files, "MAX_CHECKPOINTS", 1)
    reader = RunLogReader()
    path = tmp_path / "run.log"
    other = tmp_path / "other.log"
    first = '{"type":"thread.started"}'
    next_turn = '{"type":"turn.started"}'
    path.write_text(first + "\n")
    await reader.progress(path, None, None)
    await reader.progress(path, None, None)
    with path.open("a") as handle:
        handle.write(next_turn + "\n")
    await reader.progress(path, None, None)
    assert seen == [first, next_turn]
    other.write_text("")
    await reader.progress(other, None, None)
    await reader.progress(path, None, None)
    assert seen == [first, next_turn] * 2

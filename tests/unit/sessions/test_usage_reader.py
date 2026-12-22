"""One transcript may be shared by overlapping page refreshes."""

import asyncio
import json
import os
import threading
from pathlib import Path
from typing import override
from unittest.mock import Mock

import pytest

from code_factory.sessions.adapters import TranscriptReader
from code_factory.sessions.models import Usage
from code_factory.sessions.rules.usage import Totals
from code_factory.sessions.service import usage as usage_module
from code_factory.sessions.service.usage import UsageReader


def record(name: str, count: int) -> bytes:
    message = {"id": name, "usage": {"input_tokens": count}}
    return (json.dumps({"message": message}) + "\n").encode()


class Reader(TranscriptReader):
    def __init__(self) -> None:
        super().__init__()
        self.offsets: list[int] = []
        self.started = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()
        self.fail_once = False

    @override
    async def read_chunk(self, path: str, offset: int, size: int) -> bytes:
        self.offsets.append(offset)
        self.started.set()
        await self.resume.wait()
        if self.fail_once:
            self.fail_once = False
            return b""
        return await super().read_chunk(path, offset, size)


async def test_same_size_rewrite_and_larger_replacement_forget_the_previous_totals(
    tmp_path: Path,
) -> None:
    path = tmp_path / "session.jsonl"
    path.write_bytes(record("a", 1))
    before = path.stat()
    usage = UsageReader(Mock(), Reader())
    assert (await usage._file_usage(str(path))).input == 1
    path.write_bytes(record("b", 2))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    assert (await usage._file_usage(str(path))).input == 2
    fresh = tmp_path / "fresh"
    fresh.write_bytes(record("c", 3) + record("d", 4))
    fresh.replace(path)
    assert (await usage._file_usage(str(path))).input == 7


async def test_a_vanished_path_discards_the_cache_even_if_the_file_returns_with_its_old_time(
    tmp_path: Path,
) -> None:
    path = tmp_path / "session.jsonl"
    path.write_bytes(record("a", 1))
    before = path.stat()
    usage = UsageReader(Mock(), Reader())
    assert (await usage._file_usage(str(path))).input == 1
    away = path.rename(tmp_path / "away")
    assert await usage._file_usage(str(path)) == Usage()
    away.write_bytes(record("a", 7))
    os.utime(away, ns=(before.st_atime_ns, before.st_mtime_ns))
    away.rename(path)
    assert (await usage._file_usage(str(path))).input == 7


async def test_two_refreshes_read_the_same_bytes_once(tmp_path: Path) -> None:
    path = tmp_path / "session.jsonl"
    path.write_bytes(record("a", 9))
    reader = Reader()
    usage = UsageReader(Mock(), reader)
    first, second = await asyncio.gather(*(usage._file_usage(str(path)) for _ in range(2)))
    assert first == second == Usage(input=9)
    assert reader.offsets == [0]


async def test_cancelled_reader_can_retry_from_the_previous_offset(tmp_path: Path) -> None:
    path = tmp_path / "session.jsonl"
    first = record("a", 9)
    path.write_bytes(first)
    reader = Reader()
    usage = UsageReader(Mock(), reader)
    assert (await usage._file_usage(str(path))).input == 9
    path.write_bytes(first + record("b", 7))
    reader.started.clear()
    reader.resume.clear()
    task = asyncio.create_task(usage._file_usage(str(path)))
    await reader.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    reader.resume.set()
    assert (await usage._file_usage(str(path))).input == 16
    assert reader.offsets == [0, len(first), len(first)]


async def test_a_transient_read_error_does_not_label_an_empty_result_as_current(
    tmp_path: Path,
) -> None:
    path = tmp_path / "session.jsonl"
    path.write_bytes(record("a", 9))
    reader = Reader()
    reader.fail_once = True
    usage = UsageReader(Mock(), reader)
    assert await usage._file_usage(str(path)) == Usage()
    assert (await usage._file_usage(str(path))).input == 9


async def test_a_record_past_the_cap_cannot_pin_reads_or_leave_partial_totals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(usage_module, "TRANSCRIPT_CHUNK_BYTES", 32)
    monkeypatch.setattr(usage_module, "TRANSCRIPT_LINE_LIMIT_BYTES", 128)
    path = tmp_path / "session.jsonl"
    first = record("a", 7)
    path.write_bytes(first + record("b" * 256, 13))
    reader = Reader()
    usage = UsageReader(Mock(), reader)
    assert await usage._file_usage(str(path)) == Usage()
    reads = len(reader.offsets)
    with path.open("ab") as handle:
        handle.write(record("c", 5))
    assert await usage._file_usage(str(path)) == Usage()
    assert len(reader.offsets) == reads
    path.write_bytes(record("d", 8))
    assert (await usage._file_usage(str(path))).input == 8


async def test_json_processing_runs_off_the_loop_and_a_cache_hit_skips_the_fold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "session.jsonl"
    path.write_bytes(record("a", 9))
    loop_thread = threading.get_ident()
    parsing: list[int] = []
    absorb = Totals.absorb_text

    def observed(totals: Totals, text: str) -> int:
        parsing.append(threading.get_ident())
        return absorb(totals, text)

    monkeypatch.setattr(Totals, "absorb_text", observed)
    usage = UsageReader(Mock(), Reader())
    for _ in range(2):
        assert (await usage._file_usage(str(path))).input == 9
    assert len(parsing) == 1
    assert loop_thread not in parsing

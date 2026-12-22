"""What sessions spent: tokens and reported cost, read incrementally from their transcripts.

Each request names the sessions on the page. The reader resumes appended files, reuses totals
for unchanged files and starts over for a new identity, truncation or same-size rewrite.
"""

import asyncio
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from weakref import WeakValueDictionary

from anyio import CapacityLimiter, to_thread

from code_factory.platform.db import UnitOfWork
from code_factory.platform.file_changes import watch_files
from code_factory.sessions.adapters import (
    TRANSCRIPT_CHUNK_BYTES,
    TRANSCRIPT_LINE_LIMIT_BYTES,
    TranscriptReader,
    TranscriptStamp,
)
from code_factory.sessions.models import Usage
from code_factory.sessions.repository import ViewRepository
from code_factory.sessions.rules.usage import Totals, summed, transcript_files

KEPT_TRANSCRIPTS = 500


@dataclass(slots=True)
class _Kept:
    """What a transcript held when last read: its size and time, and how much the totals cover."""

    seen: TranscriptStamp
    offset: int = 0
    totals: Totals = field(default_factory=Totals)
    # Not UTF-8 text: it counts for nothing.
    unreadable: bool = False

    def consume(self, parts: list[bytes]) -> int:
        """Decode and fold complete records on a worker while detached from the cache."""
        chunk = b"".join(parts)
        try:
            text = chunk.decode("utf-8")
        except UnicodeDecodeError as error:
            if error.reason != "unexpected end of data":
                self.unreadable = True
                return 0
            # A half-written last character waits for its rest.
            text = chunk[: error.start].decode("utf-8")
        return self.totals.absorb_text(text)


def _json(usage: Usage) -> dict[str, object]:
    return {
        "input": usage.input,
        "output": usage.output,
        "cache_read": usage.cache_read,
        "cache_write": usage.cache_write,
        "cost": usage.cost,
        "reported_at": usage.reported_at,
        "cost_incomplete": usage.cost_incomplete,
    }


class UsageReader:
    """Usage of sessions from their transcripts, with a bounded memory of what was read."""

    def __init__(
        self,
        uow: UnitOfWork,
        transcripts: TranscriptReader,
        *,
        kept: int = KEPT_TRANSCRIPTS,
        spool_prefix: str = "",
    ) -> None:
        self._uow = uow
        self._transcripts = transcripts
        self._limit = kept
        self._spool_prefix = spool_prefix
        self._kept: OrderedDict[str, _Kept] = OrderedDict()
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._parsing = CapacityLimiter(2)

    async def watch(self, ids: tuple[str, ...], changed: Callable[[], None]) -> None:
        """Watch server-resolved files, including subagent files created after subscription."""
        async with self._uow() as session:
            found = await ViewRepository(session).transcripts(ids, spool_prefix=self._spool_prefix)
        files = {Path(name) for name in found.values() if name and Path(name).is_absolute()}
        await watch_files(files, {path.with_suffix("") / "subagents" for path in files}, changed)

    async def usage(self, session_ids: tuple[str, ...] = ()) -> dict[str, dict[str, object]]:
        """The usage of each named known session (every session when none is named)."""
        async with self._uow() as session:
            found = await ViewRepository(session).transcripts(
                session_ids or None, spool_prefix=self._spool_prefix
            )
        order = list(dict.fromkeys(session_ids)) if session_ids else list(found)
        return {
            session_id: _json(await self._session_usage(found[session_id]))
            for session_id in order
            if session_id in found
        }

    async def _session_usage(self, transcript: str) -> Usage:
        names = (
            await self._transcripts.listdir(
                str(PurePosixPath(transcript).with_suffix("") / "subagents")
            )
            if transcript
            else []
        )
        return summed(
            [await self._file_usage(path) for path in transcript_files(names, transcript)]
        )

    async def _file_usage(self, path: str) -> Usage:
        # Recheck the file after any in-flight reader settles. A cancelled waiter
        # never cancels its neighbour or leaves a lock behind for an evicted path.
        async with self._locks.setdefault(path, asyncio.Lock()):
            return await self._current(path)

    async def _current(self, path: str) -> Usage:
        status = await self._transcripts.stat(path)
        if status is None:
            self._kept.pop(path, None)
            return Usage()
        kept = self._kept.get(path)
        if kept is not None and kept.seen == status:
            self._kept.move_to_end(path)
        else:
            if (
                kept is None
                or status.identity != kept.seen.identity
                or status.size <= kept.seen.size
            ):
                kept = _Kept(status)
            if not await self._read(path, status.size, kept):
                return Usage()
            kept.seen = status
            self._kept[path] = kept
            self._kept.move_to_end(path)
            self.trim()
        return Usage() if kept.unreadable else kept.totals.usage()

    async def _read(self, path: str, size: int, kept: _Kept) -> bool:
        """Read up to the observed size. A failed read should retry even without another write."""
        while kept.offset < size and not kept.unreadable:
            parts = await self._whole_lines(path, kept.offset, size)
            if parts is None:
                return False
            if not parts:
                # A record already exceeds the cap. Appending cannot make it shorter.
                # As with invalid UTF-8, do not report just the prefix as the total.
                kept.unreadable = True
                kept.totals = Totals()
                break
            # A worker can outlive cancellation. Until it returns, the only copy
            # it can mutate must be private to this read.
            self._kept.pop(path, None)
            consumed = await to_thread.run_sync(kept.consume, parts, limiter=self._parsing)
            if consumed == 0:
                break
            kept.offset += consumed
        return True

    async def _whole_lines(self, path: str, offset: int, size: int) -> list[bytes] | None:
        """Return chunks up to a line break or EOF, None on read failure, [] past the cap."""
        parts: list[bytes] = []
        limit = min(size, offset + TRANSCRIPT_LINE_LIMIT_BYTES)
        while offset < limit:
            count = min(limit - offset, TRANSCRIPT_CHUNK_BYTES)
            chunk = await self._transcripts.read_chunk(path, offset, count)
            if not chunk:
                return None
            offset += len(chunk)
            if offset == size:
                return [*parts, chunk]
            end = chunk.rfind(b"\n") + 1
            if end:
                return [*parts, chunk[:end]]
            parts.append(chunk)
        return []

    def trim(self) -> None:
        """Forget the least recently read transcripts past the bound."""
        while len(self._kept) > self._limit:
            self._kept.popitem(last=False)

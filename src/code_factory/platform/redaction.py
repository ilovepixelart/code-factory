"""Exact text replacements shared by the board and the standalone run wrapper."""

import json
import re
from collections.abc import Iterable, Iterator

Pattern = tuple[str, str]
KEY_STAND_IN = "[redacted key]"


def placeholder(name: str, text: str) -> str:
    """What stands in a log for the agent's context of `text`."""
    return f"[owner context for {name}, {len(text):,} characters]"


def _forms(text: str, replacement: str) -> list[Pattern]:
    """A literal and the two ways a JSON log may write its string body."""
    if not text:
        return []
    forms = [
        text,
        *(json.dumps(text, ensure_ascii=ascii_only)[1:-1] for ascii_only in (False, True)),
    ]
    return [(form, replacement) for form in dict.fromkeys(forms)]


def redaction_patterns(contexts: Iterable[tuple[str, str]], keys: Iterable[str]) -> list[Pattern]:
    """Keep empty values out of the matcher. No markers supplied by the output are trusted."""
    patterns = [pair for name, text in contexts for pair in _forms(text, placeholder(name, text))]
    patterns.extend(pair for key in keys for pair in _forms(key, KEY_STAND_IN))
    return patterns


class Redaction:
    """Literal byte patterns shared by whole-text and streaming log redaction."""

    def __init__(self, patterns: Iterable[Pattern]) -> None:
        self._stand_ins: dict[bytes, bytes] = {}
        for found, stand_in in patterns:
            if found:
                self._stand_ins.setdefault(found.encode(), stand_in.encode())
        ordered = sorted(self._stand_ins, key=len, reverse=True)
        self._regex = re.compile(b"|".join(map(re.escape, ordered))) if ordered else None
        self._hold = len(ordered[0]) - 1 if ordered else 0
        self._line_safe = all(b"\n" not in found for found in ordered)

    @classmethod
    def of_contexts(
        cls, contexts: list[tuple[str, str]], keys: list[str] | None = None
    ) -> Redaction | None:
        """Redact current and retained owner contexts and any credentials given to a run."""
        patterns = redaction_patterns(contexts, keys or ())
        return cls(patterns) if patterns else None

    def safe_prefix(self, data: bytes) -> int:
        """Keep any suffix that may start a match. Flush complete lines for single-line keys."""
        boundary = data.rfind(b"\n") + 1 if self._line_safe else 0
        return max(boundary, len(data) - self._hold)

    def spans(self, data: bytes, limit: int) -> Iterator[tuple[int, int, bytes]]:
        """All matches starting before the safe boundary, including overlapping matches."""
        if self._regex is None:
            return
        at = 0
        while at < limit:
            match = self._regex.search(data, at)
            if match is None or match.start() >= limit:
                break
            yield match.start(), match.end(), self._stand_ins[match.group()]
            at = match.start() + 1

    def replaced(self, data: bytes) -> bytes:
        """Replace literal matches in the original bytes only."""
        return self.stream().finish(data)

    def apply(self, text: str) -> str:
        """Replace matches in text."""
        return self.replaced(text.encode()).decode(errors="replace")

    def stream(self) -> RedactedStream:
        """Start an independent stream with the same patterns."""
        return RedactedStream(self)


class RedactedStream:
    """Bounded lookahead keeps a second secret starting inside the first fully hidden."""

    def __init__(self, redaction: Redaction) -> None:
        self._redaction = redaction
        self._held = b""
        self._covered = 0

    def push(self, chunk: bytes) -> bytes:
        """Release bytes that can no longer start a longer match."""
        data = self._held + chunk
        return self._emit(data, self._redaction.safe_prefix(data))

    def finish(self, chunk: bytes = b"") -> bytes:
        """Flush the remainder at end of stream."""
        data = self._held + chunk
        return self._emit(data, len(data))

    def _emit(self, data: bytes, limit: int) -> bytes:
        out = bytearray()
        at = self._covered
        for start, end, replacement in self._redaction.spans(data, limit):
            if start >= at:
                out.extend(data[at:start])
                out.extend(replacement)
            at = max(at, end)
        out.extend(data[at:limit])
        # The retained prefix may already be masked. Scan it for overlaps next time
        # without ever emitting those bytes a second time.
        self._covered = max(at - limit, 0)
        self._held = data[limit:]
        return bytes(out)

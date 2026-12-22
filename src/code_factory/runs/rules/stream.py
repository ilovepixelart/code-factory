"""Turn the board's optional context patterns and runtime credentials into a log stream."""

from collections.abc import Mapping, Sequence

from code_factory.platform.redaction import (
    KEY_STAND_IN,
    Pattern,
    RedactedStream,
    Redaction,
    redaction_patterns,
)
from code_factory.runs.rules.redaction import run_keys


class OutputRedaction(RedactedStream):
    """The wrapper needs only the standard library before the server starts."""

    def __init__(self, patterns: Sequence[Pattern]) -> None:
        super().__init__(Redaction(patterns))

    @classmethod
    def for_run(cls, env: Mapping[str, str], extra: object) -> OutputRedaction:
        """Apply credentials even without a context file and validate any additional patterns."""
        if not isinstance(extra, list):
            raise TypeError("Invalid redaction list")
        keys = redaction_patterns((), run_keys(env))
        patterns = keys.copy()
        for pair in extra:
            match pair:
                case [str(found), str(stand_in)] if found:
                    if any(key in stand_in for key, _ in keys):
                        stand_in = KEY_STAND_IN
                    patterns.append((found, stand_in))
                case _:
                    raise ValueError("Invalid redaction pattern")
        return cls(patterns)

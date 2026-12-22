"""Count and inspect SQL on one test connection without retaining parameter values."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncConnection


@contextmanager
def recorded(connection: AsyncConnection) -> Generator[list[str]]:
    seen: list[str] = []

    def spy(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:  # noqa: ANN401
        seen.append(statement)

    event.listen(connection.sync_connection, "before_cursor_execute", spy)
    try:
        yield seen
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", spy)

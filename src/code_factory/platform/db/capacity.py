"""A point-in-time estimate of PostgreSQL connection headroom across databases."""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class ConnectionCapacity:
    """Count ordinary client slots after this diagnostic disconnects."""

    maximum: int
    reserved: int
    clients: int
    unknown: int

    @property
    def headroom(self) -> int:
        """An upper bound when the login cannot see every backend type."""
        return max(0, self.maximum - self.reserved - self.clients)


async def read_capacity(session: AsyncSession) -> ConnectionCapacity:
    """Exclude our own backend and count idle clients too. Never fetch session details."""
    result = await session.execute(
        text("""
        SELECT current_setting('max_connections')::int AS maximum,
               current_setting('superuser_reserved_connections')::int
                 + coalesce(current_setting('reserved_connections', true)::int, 0) AS reserved,
               count(*) FILTER (WHERE backend_type = 'client backend') AS clients,
               count(*) FILTER (WHERE backend_type IS NULL) AS unknown
          FROM pg_catalog.pg_stat_activity
         WHERE pid <> pg_backend_pid()
    """)
    )
    row = result.one()
    return ConnectionCapacity(
        maximum=int(row.maximum),
        reserved=int(row.reserved),
        clients=int(row.clients),
        unknown=int(row.unknown),
    )

"""Recover unambiguous owner time recorded under zero-padded ticket IDs."""

from collections.abc import Sequence

from alembic import op

revision: str = "c3e7ff157a61"
down_revision: str | Sequence[str] | None = "b9c1a2e63df8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Old rows have no timestamp. Conflicting inputs cannot be ordered reliably.
    op.execute("""
        INSERT INTO factory_owner_time (ticket_id, pull_url, active_minutes, hourly_rate_usd)
        SELECT 'CF-' || ltrim(substr(ticket_id, 4), '0'), pull_url,
               min(active_minutes), min(hourly_rate_usd)
          FROM factory_owner_time
         WHERE ticket_id ~ '^CF-0+[1-9][0-9]*$'
         GROUP BY ltrim(substr(ticket_id, 4), '0'), pull_url
        HAVING min(active_minutes) = max(active_minutes)
           AND min(hourly_rate_usd) = max(hourly_rate_usd)
        ON CONFLICT (ticket_id, pull_url) DO NOTHING
    """)


def downgrade() -> None:
    """Both schema versions can read recovered entries. Preserve subsequent owner edits."""

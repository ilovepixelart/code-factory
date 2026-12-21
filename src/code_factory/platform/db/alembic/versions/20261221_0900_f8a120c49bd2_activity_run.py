"""Index ticket activity by run without rewriting or deduplicating history."""

import sqlalchemy as sa
from alembic import op

revision = "f8a120c49bd2"
down_revision = "e6c0c471934a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_ticket_activity_run",
        "ticket_activity",
        ["ticket_number", sa.literal_column("left(data ->> 'run', 64)")],
        postgresql_where=sa.text("jsonb_typeof(data -> 'run') = 'string'"),
    )


def downgrade() -> None:
    op.drop_index("ix_ticket_activity_run", table_name="ticket_activity")

"""Publish each installation's last heartbeat and capabilities."""

import sqlalchemy as sa
from alembic import op

revision = "3ea61aa9d98f"
down_revision = "d7b6aa3258c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_presence",
        sa.Column("factory_id", sa.Text(), primary_key=True),
        sa.Column("beat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("report", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("factory_presence")

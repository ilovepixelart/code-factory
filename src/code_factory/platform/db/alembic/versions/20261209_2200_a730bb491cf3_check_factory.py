"""Bind check execution to the installation that owns its checkout."""

import sqlalchemy as sa
from alembic import op

revision = "a730bb491cf3"
down_revision = "f721ae093ce5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "check_runs", sa.Column("factory_id", sa.Text(), nullable=False, server_default="")
    )


def downgrade() -> None:
    op.drop_column("check_runs", "factory_id")

"""Keep a bounded, masked final run diagnostic alongside the run it belongs to."""

import sqlalchemy as sa
from alembic import op

revision = "e6c0c471934a"
down_revision = "3ea61aa9d98f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("shared_tail", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("runs", "shared_tail")

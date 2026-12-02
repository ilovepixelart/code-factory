"""Retain the changed paths from a pull reading for board overlap hints."""

import sqlalchemy as sa
from alembic import op

revision = "3eb571ac820d"
down_revision = "bc15a8e64f92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "delivery_pulls",
        sa.Column("file_paths", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("delivery_pulls", "file_paths")

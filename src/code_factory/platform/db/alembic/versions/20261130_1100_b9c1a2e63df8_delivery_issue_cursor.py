"""Checkpoint GitHub issue pagination on the existing delivery poll claim."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9c1a2e63df8"
down_revision: str | Sequence[str] | None = "66ce2ea27fe1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "delivery_polls",
        sa.Column("issue_cursor", sa.Text(), nullable=False, server_default=sa.text("''")),
    )


def downgrade() -> None:
    op.drop_column("delivery_polls", "issue_cursor")

"""Distinguish tracker references from issues admitted for ticket creation."""

import sqlalchemy as sa
from alembic import op

revision = "74c62f38b20a"
down_revision = "b9d4e128ca73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "delivery_intake",
        sa.Column("reference_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("delivery_intake", "reference_only")

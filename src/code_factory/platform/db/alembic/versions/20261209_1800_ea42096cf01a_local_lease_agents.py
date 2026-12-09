"""Identify the installation contributing the agent on a shared ticket claim."""

import sqlalchemy as sa
from alembic import op

revision = "ea42096cf01a"
down_revision = "b9d73f41e560"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "team_leases", sa.Column("factory_id", sa.Text(), nullable=False, server_default="")
    )


def downgrade() -> None:
    op.drop_column("team_leases", "factory_id")

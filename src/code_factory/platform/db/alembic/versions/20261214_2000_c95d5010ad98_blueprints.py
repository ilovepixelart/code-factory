"""Record the selected workflow before a ticket is dispatched."""

import sqlalchemy as sa
from alembic import op

revision = "c95d5010ad98"
down_revision = "b952c1f405ab"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "check_blueprints",
        sa.Column("ticket", sa.Text(), primary_key=True),
        sa.Column("revision", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("check_blueprints")

"""Persist whether a scheduler decision requires the owner."""

import sqlalchemy as sa
from alembic import op

revision = "a301fd65c99e"
down_revision = "c3e7ff157a61"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "follower_queue_plan",
        sa.Column("requires_owner", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        "UPDATE follower_queue_plan SET requires_owner = true WHERE note LIKE 'not started: %'"
    )


def downgrade() -> None:
    op.drop_column("follower_queue_plan", "requires_owner")

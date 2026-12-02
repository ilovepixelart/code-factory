"""Record capacity decisions independently of the displayed queue note."""

import sqlalchemy as sa
from alembic import op

revision = "bc15a8e64f92"
down_revision = "a301fd65c99e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing plans keep their note; the next scheduler pass classifies them.
    op.add_column(
        "follower_queue_plan",
        sa.Column("waiting_for_capacity", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("follower_queue_plan", "waiting_for_capacity")

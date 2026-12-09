"""Keep a worktree trust record with its owning installation."""

import sqlalchemy as sa
from alembic import op

revision = "ba4369f57ac1"
down_revision = "ea42096cf01a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "git_trees", sa.Column("factory_id", sa.Text(), nullable=False, server_default="")
    )


def downgrade() -> None:
    op.drop_column("git_trees", "factory_id")

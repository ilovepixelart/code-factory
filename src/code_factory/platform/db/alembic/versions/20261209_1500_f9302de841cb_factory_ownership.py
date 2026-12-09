"""Associate machine-local resources with their originating Factory."""

import sqlalchemy as sa
from alembic import op

revision = "f9302de841cb"
down_revision = "103b6fe532d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("runs", "permission_requests", "run_previews"):
        op.add_column(table, sa.Column("factory_id", sa.Text(), nullable=False, server_default=""))
    op.add_column("runs", sa.Column("stop_requested", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "stop_requested")
    for table in ("run_previews", "permission_requests", "runs"):
        op.drop_column(table, "factory_id")

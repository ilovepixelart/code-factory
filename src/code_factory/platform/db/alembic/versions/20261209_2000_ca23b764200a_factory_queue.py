"""Keep the scheduler decisions of each installation independently."""

import sqlalchemy as sa
from alembic import op

revision = "ca23b764200a"
down_revision = "ba4369f57ac1"
branch_labels = None
depends_on = None

TABLE = "follower_queue_plan"
KEY = "pk_follower_queue_plan"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("factory_id", sa.Text(), nullable=False, server_default=""))
    op.drop_constraint(KEY, TABLE, type_="primary")
    op.create_primary_key(KEY, TABLE, ["ticket_number", "factory_id"])


def downgrade() -> None:
    op.execute("DELETE FROM follower_queue_plan WHERE factory_id <> ''")
    op.drop_constraint(KEY, TABLE, type_="primary")
    op.create_primary_key(KEY, TABLE, ["ticket_number"])
    op.drop_column(TABLE, "factory_id")

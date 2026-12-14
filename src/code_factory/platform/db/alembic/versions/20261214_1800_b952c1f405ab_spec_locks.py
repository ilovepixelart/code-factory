"""Pin owner spec requirements across installations."""

import sqlalchemy as sa
from alembic import op

revision = "b952c1f405ab"
down_revision = "a730bb491cf3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "check_spec_locks",
        sa.Column("ticket", sa.Text(), primary_key=True),
        sa.Column("request_digest", sa.Text(), nullable=False),
        sa.Column("receipt_digest", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("check_spec_locks")

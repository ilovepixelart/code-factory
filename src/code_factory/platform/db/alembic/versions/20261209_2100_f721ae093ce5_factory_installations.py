"""Register each named Factory's stable local state identity."""

import sqlalchemy as sa
from alembic import op

revision = "f721ae093ce5"
down_revision = "ca23b764200a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_installations",
        sa.Column("name", sa.Text(), primary_key=True),
        sa.Column("identity", sa.Uuid(), nullable=False, unique=True),
    )


def downgrade() -> None:
    op.drop_table("factory_installations")

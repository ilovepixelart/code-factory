"""Store the owner-selected Atlassian Cloud hostname for each Factory profile."""

import sqlalchemy as sa
from alembic import op

revision = "f972a96f47ab"
down_revision = "f8a120c49bd2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "delivery_atlassian_sites",
        sa.Column("profile", sa.Text(), primary_key=True),
        sa.Column("hostname", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("delivery_atlassian_sites")

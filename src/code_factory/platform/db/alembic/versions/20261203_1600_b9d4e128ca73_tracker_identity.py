"""Associate intake receipts with provider issue IDs as issues are next observed."""

import sqlalchemy as sa
from alembic import op

revision = "b9d4e128ca73"
down_revision = "62d198ab340f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in ("namespace", "external_id", "current_url"):
        op.add_column(
            "delivery_intake", sa.Column(column, sa.Text(), nullable=False, server_default="")
        )
    op.create_index(
        "uq_delivery_intake_external",
        "delivery_intake",
        ["repository", "tracker", "namespace", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id != ''"),
    )


def downgrade() -> None:
    op.drop_index("uq_delivery_intake_external", table_name="delivery_intake")
    for column in ("current_url", "external_id", "namespace"):
        op.drop_column("delivery_intake", column)

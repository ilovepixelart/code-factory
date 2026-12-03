"""Index current tracker URLs within each destination repository."""

from alembic import op

revision = "913d7bc01a45"
down_revision = "74c62f38b20a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_delivery_intake_current_url", "delivery_intake", ["repository", "current_url"]
    )


def downgrade() -> None:
    op.drop_index("ix_delivery_intake_current_url", table_name="delivery_intake")

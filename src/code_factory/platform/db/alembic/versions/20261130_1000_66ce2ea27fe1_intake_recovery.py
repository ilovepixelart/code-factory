"""Keep issue intake intents and unresolved tracker links across restarts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "66ce2ea27fe1"
down_revision: str | Sequence[str] | None = "4a28f87e33b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LINKS = "ticket_intake_links"


def upgrade() -> None:
    """Existing completed intake receipts stay intact."""
    op.alter_column("delivery_intake", "ticket_id", existing_type=sa.Text(), nullable=True)
    op.create_index(
        "ix_delivery_intake_pending",
        "delivery_intake",
        ["repository"],
        postgresql_where=sa.text("ticket_id IS NULL"),
    )
    op.create_table(
        _LINKS,
        sa.Column("repository", sa.Text(), primary_key=True),
        sa.Column("source", sa.Text(), primary_key=True),
        sa.Column("kind", sa.Text(), primary_key=True),
        sa.Column("target", sa.Text(), primary_key=True),
        sa.Column("settled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint(
            "kind IN ('parent', 'blocked_by')", name=op.f("ck_ticket_intake_links_known_kind")
        ),
    )
    op.create_index(
        "ix_ticket_intake_links_pending",
        _LINKS,
        ["repository", "source"],
        postgresql_where=sa.text("NOT settled"),
    )


def downgrade() -> None:
    """Keep completed receipts and existing local ticket links."""
    op.drop_table(_LINKS)
    op.drop_index("ix_delivery_intake_pending", table_name="delivery_intake")
    op.execute("DELETE FROM delivery_intake WHERE ticket_id IS NULL")
    op.alter_column("delivery_intake", "ticket_id", existing_type=sa.Text(), nullable=False)

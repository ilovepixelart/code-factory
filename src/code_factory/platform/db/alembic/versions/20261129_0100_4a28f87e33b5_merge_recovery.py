"""Persist merge intent and local completion independently of the remote pull state."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4a28f87e33b5"
down_revision: str | Sequence[str] | None = "a2efa452d97e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "delivery_events"
_CONSTRAINT = "ck_delivery_events_known_kind"
_PREVIOUS = (
    "'ship_started', 'ship_pushed', 'ship_failed', 'pull_request', 'branch_pushed', "
    "'merged_pull_request', 'merge_failed', 'merge_base_unread', 'retargeted_pull_request'"
)
_PENDING = "kind = 'merged_pull_request' AND NOT finalized"
_INDEX = "ix_delivery_events_unfinalized_merge"


def upgrade() -> None:
    """Keep historical events settled and leave newly confirmed merges pending."""
    op.drop_constraint(op.f(_CONSTRAINT), _TABLE, type_="check")
    op.create_check_constraint(op.f(_CONSTRAINT), _TABLE, f"kind IN ({_PREVIOUS}, 'merge_started')")
    op.add_column(
        _TABLE, sa.Column("finalized", sa.Boolean(), nullable=False, server_default=sa.true())
    )
    op.alter_column(_TABLE, "finalized", server_default=sa.false())
    op.create_index(_INDEX, _TABLE, ["ticket_number", "url"], postgresql_where=sa.text(_PENDING))


def downgrade() -> None:
    """Remove recovery markers, keeping confirmed merges."""
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_column(_TABLE, "finalized")
    op.drop_constraint(op.f(_CONSTRAINT), _TABLE, type_="check")
    op.execute("DELETE FROM delivery_events WHERE kind = 'merge_started'")
    op.create_check_constraint(op.f(_CONSTRAINT), _TABLE, f"kind IN ({_PREVIOUS})")

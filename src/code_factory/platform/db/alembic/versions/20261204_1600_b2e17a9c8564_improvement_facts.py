"""Expose the Delivery facts used by the improvement read model."""

from alembic import op

revision = "b2e17a9c8564"
down_revision = "4d203be11e98"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE VIEW improvement_pull_facts AS
        SELECT p.url, p.repository, p.opened_at, p.state, t.title
        FROM delivery_pull_history p JOIN tickets t ON t.number = p.ticket_number
    """)


def downgrade() -> None:
    op.execute("DROP VIEW improvement_pull_facts")

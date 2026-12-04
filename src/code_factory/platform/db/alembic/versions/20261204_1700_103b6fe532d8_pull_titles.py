"""Keep observed PR titles for current pulls and retained history."""

import sqlalchemy as sa
from alembic import op

revision = "103b6fe532d8"
down_revision = "b2e17a9c8564"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("delivery_pulls", "delivery_pull_history"):
        op.add_column(table, sa.Column("title", sa.Text(), nullable=False, server_default=""))
    op.execute("""
        CREATE OR REPLACE VIEW improvement_pull_facts AS
        SELECT p.url, p.repository, p.opened_at, p.state,
               coalesce(nullif(p.title, ''), t.title) AS title
        FROM delivery_pull_history p JOIN tickets t ON t.number = p.ticket_number
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE VIEW improvement_pull_facts AS
        SELECT p.url, p.repository, p.opened_at, p.state, t.title AS title
        FROM delivery_pull_history p JOIN tickets t ON t.number = p.ticket_number
    """)
    for table in ("delivery_pulls", "delivery_pull_history"):
        op.drop_column(table, "title")

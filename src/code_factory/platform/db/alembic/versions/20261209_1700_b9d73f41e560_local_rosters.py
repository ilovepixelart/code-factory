"""Scope agent definitions and model connections to the installation that uses them."""

import sqlalchemy as sa
from alembic import op

revision = "b9d73f41e560"
down_revision = "63f21ba435d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("agents", "connections"):
        op.add_column(table, sa.Column("factory_id", sa.Text(), nullable=False, server_default=""))
        op.drop_constraint(f"uq_{table}_name", table, type_="unique")
        op.create_unique_constraint(f"uq_{table}_factory_id", table, ["factory_id", "name"])


def downgrade() -> None:
    for table in ("agents", "connections"):
        op.create_unique_constraint(f"uq_{table}_name", table, ["name"])
        op.drop_constraint(f"uq_{table}_factory_id", table, type_="unique")
        op.drop_column(table, "factory_id")

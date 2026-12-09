"""Keep each installation's checkout registration local."""

import sqlalchemy as sa
from alembic import op

revision = "63f21ba435d9"
down_revision = "f9302de841cb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "repositories", sa.Column("factory_id", sa.Text(), nullable=False, server_default="")
    )
    op.drop_constraint("uq_repositories_name", "repositories", type_="unique")
    op.create_unique_constraint(
        "uq_repositories_factory_id", "repositories", ["factory_id", "name"]
    )


def downgrade() -> None:
    op.create_unique_constraint("uq_repositories_name", "repositories", ["name"])
    op.drop_constraint("uq_repositories_factory_id", "repositories", type_="unique")
    op.drop_column("repositories", "factory_id")

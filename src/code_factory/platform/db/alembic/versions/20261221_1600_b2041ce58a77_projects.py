"""Register existing checkout roots without accessing any host filesystem."""

import sqlalchemy as sa
from alembic import op

revision = "b2041ce58a77"
down_revision = "f972a96f47ab"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "git_providers",
        sa.Column("factory_id", sa.Text(), primary_key=True),
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("namespace", sa.Text(), nullable=False),
        sa.Column("credential", sa.Text(), nullable=False),
        sa.UniqueConstraint("factory_id", "host", "namespace"),
    )
    op.create_table(
        "project_settings",
        sa.Column("factory_id", sa.Text(), primary_key=True),
        sa.Column("root", sa.Text(), primary_key=True),
        sa.Column("config", sa.Text()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider", sa.Text()),
        sa.Column("allow_override", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("origin", sa.Text()),
    )
    op.execute(
        "INSERT INTO project_settings (factory_id, root) "
        "SELECT DISTINCT factory_id, path FROM repositories"
    )


def downgrade() -> None:
    op.drop_table("project_settings")
    op.drop_table("git_providers")

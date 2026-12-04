"""Refresh Archive when release membership or a stage declaration changes."""

from alembic import op

revision = "a94f710ec2d6"
down_revision = "4dbd72ca940f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A published release names its tickets here. A declaration can mask or reveal that stage.
    for table in ("release_tickets", "stage_declarations"):
        op.execute(
            f"CREATE TRIGGER archive_membership AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION notify_factory_views('archive')"
        )


def downgrade() -> None:
    for table in ("release_tickets", "stage_declarations"):
        op.execute(f"DROP TRIGGER archive_membership ON {table}")

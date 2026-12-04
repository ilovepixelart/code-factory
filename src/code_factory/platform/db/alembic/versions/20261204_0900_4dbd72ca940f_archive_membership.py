"""Notify active archive readers when a ticket enters or leaves the archive."""

from alembic import op

revision = "4dbd72ca940f"
down_revision = "913d7bc01a45"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TRIGGER archive_membership_update AFTER UPDATE OF archived ON tickets
        FOR EACH ROW WHEN (OLD.archived IS DISTINCT FROM NEW.archived)
        EXECUTE FUNCTION notify_factory_views('archive')
    """)
    op.execute("""
        CREATE TRIGGER archive_membership_insert AFTER INSERT ON tickets
        FOR EACH ROW WHEN (NEW.archived) EXECUTE FUNCTION notify_factory_views('archive')
    """)
    op.execute("""
        CREATE TRIGGER archive_membership_delete AFTER DELETE ON tickets
        FOR EACH ROW WHEN (OLD.archived) EXECUTE FUNCTION notify_factory_views('archive')
    """)


def downgrade() -> None:
    for operation in ("delete", "insert", "update"):
        op.execute(f"DROP TRIGGER archive_membership_{operation} ON tickets")

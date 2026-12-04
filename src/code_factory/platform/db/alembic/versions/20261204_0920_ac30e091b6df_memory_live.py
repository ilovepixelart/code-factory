"""Signal active Memory readers after entry changes."""

from alembic import op

revision = "ac30e091b6df"
down_revision = "a94f710ec2d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TRIGGER memory_live_membership AFTER INSERT OR DELETE ON memory_entries
        FOR EACH ROW EXECUTE FUNCTION notify_factory_views('memory')
    """)
    op.execute("""
        CREATE TRIGGER memory_live_update AFTER UPDATE ON memory_entries
        FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*)
        EXECUTE FUNCTION notify_factory_views('memory')
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER memory_live_update ON memory_entries")
    op.execute("DROP TRIGGER memory_live_membership ON memory_entries")

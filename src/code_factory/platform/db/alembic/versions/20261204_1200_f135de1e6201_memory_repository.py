"""Publish the repository affected by a Memory entry change."""

from alembic import op

revision = "f135de1e6201"
down_revision = "aa13746bd3e8"
branch_labels = None
depends_on = None


def _triggers(function: str) -> None:
    op.execute(
        "CREATE OR REPLACE TRIGGER memory_live_membership AFTER INSERT OR DELETE "
        f"ON memory_entries FOR EACH ROW EXECUTE FUNCTION {function}"
    )
    op.execute(
        "CREATE OR REPLACE TRIGGER memory_live_update AFTER UPDATE ON memory_entries "
        f"FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION {function}"
    )


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION notify_memory_repository() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE repo text;
        BEGIN
            FOR repo IN SELECT DISTINCT name FROM unnest(ARRAY[OLD.repository, NEW.repository])
                owners(name) WHERE name IS NOT NULL
            LOOP
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA), json_build_object(
                    'type', 'views', 'group', 'memory', 'repository', repo)::text);
            END LOOP;
            RETURN NULL;
        END $$
    """)
    _triggers("notify_memory_repository()")


def downgrade() -> None:
    _triggers("notify_factory_views('memory')")
    op.execute("DROP FUNCTION notify_memory_repository()")

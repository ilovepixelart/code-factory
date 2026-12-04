"""Include the preview owner in committed preview change notifications."""

from alembic import op

revision = "e6dae83faf2d"
down_revision = "36acda54723b"
branch_labels = None
depends_on = None


def _triggers(function: str) -> None:
    op.execute(
        "CREATE OR REPLACE TRIGGER ui_insert_delete AFTER INSERT OR DELETE ON run_previews "
        f"FOR EACH ROW EXECUTE FUNCTION {function}"
    )
    op.execute(
        "CREATE OR REPLACE TRIGGER ui_update AFTER UPDATE ON run_previews "
        f"FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION {function}"
    )


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION notify_ticket_preview() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA), json_build_object(
                    'type', 'views', 'group', 'tickets', 'ticket', 'CF-' || OLD.ticket_id,
                    'preview_repository', OLD.repository)::text);
            END IF;
            IF TG_OP <> 'DELETE' THEN
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA), json_build_object(
                    'type', 'views', 'group', 'tickets', 'ticket', 'CF-' || NEW.ticket_id,
                    'preview_repository', NEW.repository)::text);
            END IF;
            RETURN NULL;
        END $$
    """)
    _triggers("notify_ticket_preview()")


def downgrade() -> None:
    _triggers("notify_factory_views('tickets')")
    op.execute("DROP FUNCTION notify_ticket_preview()")

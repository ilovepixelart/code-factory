"""Scope ticket relationship, stage and check-run changes to their affected tickets."""

from alembic import op

revision = "aa13746bd3e8"
down_revision = "e6dae83faf2d"
branch_labels = None
depends_on = None


_STAGE_TABLES = (
    "stage_declarations",
    "stage_facts",
    "evidence_changes",
    "fix_rounds",
    "fix_halts",
    "fix_waits",
)


def _triggers(table: str, function: str) -> None:
    op.execute(
        f"CREATE OR REPLACE TRIGGER ui_insert_delete AFTER INSERT OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {function}"
    )
    op.execute(
        f"CREATE OR REPLACE TRIGGER ui_update AFTER UPDATE ON {table} "
        f"FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION {function}"
    )


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION notify_ticket_link() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE endpoint integer;
        BEGIN
            FOR endpoint IN
                SELECT DISTINCT n FROM unnest(ARRAY[
                    OLD.ticket_number, OLD.linked_number, NEW.ticket_number, NEW.linked_number
                ]) AS endpoints(n) WHERE n IS NOT NULL
            LOOP
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    json_build_object('type','views','group','tickets','ticket',
                        'CF-' || endpoint)::text);
            END LOOP;
            RETURN NULL;
        END $$
    """)
    _triggers("ticket_links", "notify_ticket_link()")
    op.execute("""
        CREATE FUNCTION notify_check_subject() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE subject_name text;
        BEGIN
            FOR subject_name IN
                SELECT DISTINCT s FROM unnest(ARRAY[OLD.subject, NEW.subject]) subjects(s)
                WHERE s IS NOT NULL
            LOOP
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    json_build_object('type','views','group','checks','ticket',
                        CASE WHEN subject_name ~ '^CF-[0-9]+$' THEN subject_name END)::text);
            END LOOP;
            RETURN NULL;
        END $$
    """)
    _triggers("check_runs", "notify_check_subject()")

    op.execute("""
        CREATE FUNCTION notify_ticket_work() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    json_build_object('type','views','group','work','ticket',
                        'CF-' || OLD.ticket_number)::text);
            END IF;
            IF TG_OP <> 'DELETE' THEN
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    json_build_object('type','views','group','work','ticket',
                        'CF-' || NEW.ticket_number)::text);
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in _STAGE_TABLES:
        _triggers(table, "notify_ticket_work()")

    op.execute("""
        CREATE FUNCTION notify_run_work() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE owner_number bigint;
        BEGIN
            -- A cost contribution also feeds the repository monthly total on other tickets.
            IF (coalesce(OLD.cost, 0) <> 0 OR coalesce(NEW.cost, 0) <> 0)
               AND (OLD.repository, OLD.started_at, OLD.cost)
                   IS DISTINCT FROM (NEW.repository, NEW.started_at, NEW.cost) THEN
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    json_build_object('type','views','group','work','ticket',NULL)::text);
                RETURN NULL;
            END IF;
            FOR owner_number IN
                SELECT DISTINCT n FROM (
                    SELECT OLD.ticket_id AS n WHERE TG_OP <> 'INSERT'
                    UNION ALL SELECT NEW.ticket_id WHERE TG_OP <> 'DELETE'
                ) owners
            LOOP
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    json_build_object('type','views','group','work','ticket',
                        'CF-' || owner_number)::text);
            END LOOP;
            RETURN NULL;
        END $$
    """)
    _triggers("runs", "notify_run_work()")


def downgrade() -> None:
    _triggers("runs", "notify_factory_views('work')")
    op.execute("DROP FUNCTION notify_run_work()")
    for table in _STAGE_TABLES:
        _triggers(table, "notify_factory_views('work')")
    op.execute("DROP FUNCTION notify_ticket_work()")
    _triggers("check_runs", "notify_factory_views('checks')")
    op.execute("DROP FUNCTION notify_check_subject()")
    _triggers("ticket_links", "notify_factory_views('tickets')")
    op.execute("DROP FUNCTION notify_ticket_link()")

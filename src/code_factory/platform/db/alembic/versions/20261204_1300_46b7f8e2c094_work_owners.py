"""Address work notifications to the ticket that owns each row."""

from alembic import op

revision = "46b7f8e2c094"
down_revision = "f135de1e6201"
branch_labels = None
depends_on = None

_NUMBERED = (
    "follower_queue_plan",
    "team_leases",
    "delivery_events",
    "delivery_issue_status",
    "delivery_pulls",
    "delivery_pull_history",
)
_KEYED = ("git_trees", "delivery_intake", "release_tickets", "check_verify_runs")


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
        CREATE FUNCTION notify_keyed_work() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE ticket text;
        BEGIN
            FOR ticket IN SELECT OLD.ticket_id WHERE TG_OP <> 'INSERT'
                          UNION SELECT NEW.ticket_id WHERE TG_OP <> 'DELETE'
            LOOP
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA), json_build_object(
                    'type', 'views', 'group', 'work', 'ticket', nullif(ticket, ''))::text);
            END LOOP;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE FUNCTION notify_lease_run_work() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE owner_number bigint;
        BEGIN
            -- A cascading delete has already notified the ticket through its parent lease.
            FOR owner_number IN SELECT DISTINCT ticket_number FROM team_leases
                WHERE id IN (OLD.lease_id, NEW.lease_id)
            LOOP
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA), json_build_object(
                    'type', 'views', 'group', 'work', 'ticket', 'CF-' || owner_number)::text);
            END LOOP;
            RETURN NULL;
        END $$
    """)
    _triggers("team_lease_runs", "notify_lease_run_work()")
    for table in _NUMBERED:
        _triggers(table, "notify_ticket_work()")
    for table in _KEYED:
        _triggers(table, "notify_keyed_work()")


def downgrade() -> None:
    for table in (*_NUMBERED, *_KEYED, "team_lease_runs"):
        _triggers(table, "notify_factory_views('work')")
    op.execute("DROP FUNCTION notify_lease_run_work()")
    op.execute("DROP FUNCTION notify_keyed_work()")

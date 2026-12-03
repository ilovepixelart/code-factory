"""Signal active UI readers after committed changes, including writes from other processes."""

from alembic import op

revision = "62d198ab340f"
down_revision = "3eb571ac820d"
branch_labels = None
depends_on = None

# Each transaction delivers at most one identical notification per group, even on bulk writes.
_GROUPS = {
    "tickets": (
        "tickets ticket_activity ticket_documents ticket_links ticket_mock_files "
        "ticket_pull_requests ticket_intake_links run_previews review_verdicts"
    ),
    "work": (
        "agent_halt board_settings column_limits runs git_trees git_merge_checks "
        "stage_declarations stage_facts follower_queue_plan team_leases team_lease_runs "
        "delivery_events delivery_intake delivery_issue_status delivery_pulls "
        "delivery_pull_history "
        "evidence_changes fix_halts fix_waits fix_rounds check_main_records check_verify_runs "
        "release_tickets releases"
    ),
    "repositories": "repositories",
    "checks": "check_runs",
    "agents": "agents agent_context_versions agent_model_checks connections",
    "attention": (
        "permission_requests permission_reviews permission_rules permission_decisions "
        "memory_entries push_targets push_failures session_run_requests"
    ),
}


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION notify_factory_views() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE ticket text;
        BEGIN
            IF TG_ARGV[0] = 'tickets' THEN
                IF TG_TABLE_NAME = 'tickets' THEN
                    ticket := 'CF-' || coalesce(NEW.number, OLD.number);
                ELSIF TG_TABLE_NAME = 'run_previews' THEN
                    ticket := 'CF-' || coalesce(NEW.ticket_id, OLD.ticket_id);
                ELSIF TG_TABLE_NAME <> 'ticket_intake_links' THEN
                    ticket := 'CF-' || coalesce(NEW.ticket_number, OLD.ticket_number);
                END IF;
            END IF;
            PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                              json_build_object('type','views','group',TG_ARGV[0],'ticket',ticket)::text);
            RETURN NULL;
        END $$
    """)
    for group, names in _GROUPS.items():
        for table in names.split():
            op.execute(
                f"CREATE TRIGGER ui_insert_delete AFTER INSERT OR DELETE ON {table} FOR EACH ROW "
                f"EXECUTE FUNCTION notify_factory_views('{group}')"
            )
            op.execute(
                f"CREATE TRIGGER ui_update AFTER UPDATE ON {table} FOR EACH ROW "
                "WHEN (OLD.* IS DISTINCT FROM NEW.*) "
                f"EXECUTE FUNCTION notify_factory_views('{group}')"
            )


def downgrade() -> None:
    for names in _GROUPS.values():
        for table in names.split():
            op.execute(f"DROP TRIGGER ui_update ON {table}")
            op.execute(f"DROP TRIGGER ui_insert_delete ON {table}")
    op.execute("DROP FUNCTION notify_factory_views()")

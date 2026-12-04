"""Notify Flow readers when merge, branch cut, or run facts change."""

from alembic import op

revision = "1d75a6ce8b24"
down_revision = "ac30e091b6df"
branch_labels = None
depends_on = None

# Re-observing the same git facts advances refreshed_at without changing the Flow report.
_CHANGES = {
    "metrics_merges": "(to_jsonb(OLD) - 'refreshed_at') IS DISTINCT FROM "
    "(to_jsonb(NEW) - 'refreshed_at')",
    "metrics_branch_cuts": "(OLD.repository, OLD.branch, OLD.cut_at) IS DISTINCT FROM "
    "(NEW.repository, NEW.branch, NEW.cut_at)",
    "delivery_pull_history": "(OLD.opened_at, OLD.state, OLD.merged_at) IS DISTINCT FROM "
    "(NEW.opened_at, NEW.state, NEW.merged_at)",
    "runs": "OLD.* IS DISTINCT FROM NEW.*",
}


def upgrade() -> None:
    for table, changed in _CHANGES.items():
        op.execute(
            f"CREATE TRIGGER flow_membership AFTER INSERT OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION notify_factory_views('flow')"
        )
        op.execute(
            f"CREATE TRIGGER flow_update AFTER UPDATE ON {table} FOR EACH ROW "
            f"WHEN ({changed}) EXECUTE FUNCTION notify_factory_views('flow')"
        )


def downgrade() -> None:
    for table in _CHANGES:
        op.execute(f"DROP TRIGGER flow_update ON {table}")
        op.execute(f"DROP TRIGGER flow_membership ON {table}")

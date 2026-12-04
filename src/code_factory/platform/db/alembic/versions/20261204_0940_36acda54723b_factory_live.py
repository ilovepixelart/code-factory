"""Notify active Factory dashboard and scorer readers of committed input changes."""

from alembic import op

revision = "36acda54723b"
down_revision = "1d75a6ce8b24"
branch_labels = None
depends_on = None

_GROUPS = {
    "runs": "factory",
    "delivery_pull_history": "factory",
    "fix_rounds": "factory",
    "factory_owner_time": "factory",
    "eval_records": "factory",
    "eval_judgements": "scorers",
}


def upgrade() -> None:
    for table, group in _GROUPS.items():
        op.execute(
            f"CREATE TRIGGER factory_membership AFTER INSERT OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION notify_factory_views('{group}')"
        )
        op.execute(
            f"CREATE TRIGGER factory_update AFTER UPDATE ON {table} FOR EACH ROW "
            f"WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION notify_factory_views('{group}')"
        )


def downgrade() -> None:
    for table in _GROUPS:
        op.execute(f"DROP TRIGGER factory_update ON {table}")
        op.execute(f"DROP TRIGGER factory_membership ON {table}")

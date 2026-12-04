"""Record completed benchmark metadata on evaluation receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "ca33de127ef9"
down_revision = "46b7f8e2c094"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("eval_records", sa.Column("benchmark", JSONB(none_as_null=True), nullable=True))

    op.create_index(
        "ix_eval_benchmark_page",
        "eval_records",
        ["recorded_at", "id"],
        postgresql_where=sa.text("benchmark IS NOT NULL"),
    )

    for operation, condition in (
        ("insert", "NEW.benchmark IS NOT NULL"),
        ("delete", "OLD.benchmark IS NOT NULL"),
        (
            "update",
            "coalesce(NEW.benchmark, OLD.benchmark) IS NOT NULL AND OLD.* IS DISTINCT FROM NEW.*",
        ),
    ):
        op.execute(
            f"CREATE TRIGGER benchmark_{operation} AFTER {operation} ON eval_records "
            f"FOR EACH ROW WHEN ({condition}) EXECUTE FUNCTION notify_factory_views('benchmarks')"
        )


def downgrade() -> None:
    for operation in ("insert", "delete", "update"):
        op.execute(f"DROP TRIGGER benchmark_{operation} ON eval_records")
    op.drop_column("eval_records", "benchmark")

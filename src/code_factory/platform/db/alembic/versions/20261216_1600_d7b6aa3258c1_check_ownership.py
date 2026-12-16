"""Fence main results by configuration and separate machine health from code verdicts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d7b6aa3258c1"
down_revision = "c95d5010ad98"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("check_runs", "check_claims", "check_main_records"):
        op.add_column(
            table, sa.Column("config_revision", sa.Text(), nullable=False, server_default="")
        )
    for name in ("factory_id", "diagnostic"):
        op.add_column(
            "check_main_records", sa.Column(name, sa.Text(), nullable=False, server_default="")
        )
    op.create_table(
        "check_health",
        sa.Column("repository", sa.Text(), primary_key=True),
        sa.Column("factory_id", sa.Text(), primary_key=True),
        sa.Column("failure", JSONB(), nullable=False),
    )
    # Historical checks have no reliable machine identity. Keep the legacy
    # empty owner rather than attributing a setup failure to a named peer.
    op.execute("""
        WITH incidents AS (
            DELETE FROM check_main_records
            WHERE exit_code <> 0 AND (
                step = 'setup' OR exit_code < 0 OR exit_code IN (125, 126, 127, 137)
            )
            RETURNING *
        )
        INSERT INTO check_health (repository, factory_id, failure)
        SELECT repository, factory_id,
               (to_jsonb(i) - 'log_path') || jsonb_build_object('log', log_path)
        FROM incidents AS i
    """)


def downgrade() -> None:
    op.execute("""
        INSERT INTO check_main_records
        SELECT (jsonb_populate_record(NULL::check_main_records,
                failure || jsonb_build_object('log_path', failure->'log'))).*
        FROM check_health WHERE factory_id = ''
        ON CONFLICT (repository) DO NOTHING
    """)
    op.drop_table("check_health")
    for name in ("factory_id", "diagnostic"):
        op.drop_column("check_main_records", name)
    for table in ("check_runs", "check_claims", "check_main_records"):
        op.drop_column(table, "config_revision")

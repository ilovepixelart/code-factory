"""Associate scorer failure evidence with a recorded delivery pull request."""

import sqlalchemy as sa
from alembic import op

revision = "4d203be11e98"
down_revision = "ca33de127ef9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "eval_improvement_links",
        sa.Column(
            "failure_id",
            sa.BigInteger(),
            sa.ForeignKey("eval_judgements.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "pull_url",
            sa.Text(),
            sa.ForeignKey("delivery_pull_history.url", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_eval_improvement_pull", "eval_improvement_links", ["pull_url"])
    op.execute("""
        CREATE TRIGGER improvement_link_changed AFTER INSERT OR DELETE ON eval_improvement_links
        FOR EACH ROW EXECUTE FUNCTION notify_factory_views('improvements')
    """)
    op.execute("""
        CREATE FUNCTION notify_linked_pull() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF EXISTS (SELECT 1 FROM eval_improvement_links WHERE pull_url = NEW.url) THEN
                PERFORM pg_notify('factory_live_' || md5(TG_TABLE_SCHEMA),
                    '{"type":"views","group":"improvements"}');
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER improvement_state AFTER UPDATE ON delivery_pull_history
        FOR EACH ROW WHEN (OLD.* IS DISTINCT FROM NEW.*) EXECUTE FUNCTION notify_linked_pull()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER improvement_state ON delivery_pull_history")
    op.execute("DROP FUNCTION notify_linked_pull()")
    op.drop_table("eval_improvement_links")

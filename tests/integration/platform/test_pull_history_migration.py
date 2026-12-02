"""Exercise the historical backfill with the rows a live installation would upgrade."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from code_factory.platform.config import Settings
from code_factory.platform.db.migrate import alembic_config, create_migration_engine


def test_recover_replaced_pull_from_events_and_preserve_current_pull(
    serve_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODE_FACTORY_DB_SCHEMA", serve_env["CODE_FACTORY_DB_SCHEMA"])
    settings = Settings(_env_file=None)
    config = alembic_config()
    command.downgrade(config, "a65e20cf7c84")

    async def seed() -> None:
        engine = create_migration_engine(settings)
        try:
            async with engine.begin() as conn:
                ticket = await conn.scalar(
                    text("""
                    INSERT INTO tickets (repository, title) VALUES ('shop', 'Checkout')
                    RETURNING number
                """)
                )
                await conn.execute(
                    text("""
                    INSERT INTO delivery_events (ticket_number, kind, url, at)
                    VALUES (:ticket, 'pull_request', 'historical', '2026-01-01'),
                           (:ticket, 'merged_pull_request', 'historical', '2026-01-02'),
                           (:ticket, 'pull_request', 'unconfirmed', '2026-01-03')
                """),
                    {"ticket": ticket},
                )
                await conn.execute(
                    text("""
                    INSERT INTO delivery_pulls
                        (ticket_number, repository, url, state, since, read_at,
                         additions, deletions)
                    VALUES (:ticket, 'shop', 'current', 'open', '2026-01-04', '2026-01-05', 8, 3)
                """),
                    {"ticket": ticket},
                )
        finally:
            await engine.dispose()

    async def history() -> list[tuple[object, ...]]:
        engine = create_migration_engine(settings)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text("""
                    SELECT url, repository, state, opened_at::date::text,
                           merged_at::date::text, changed_lines
                      FROM delivery_pull_history ORDER BY url
                """)
                )
                return [tuple(row) for row in rows]
        finally:
            await engine.dispose()

    asyncio.run(seed())
    command.upgrade(config, "head")
    assert asyncio.run(history()) == [
        ("current", "shop", "open", "2026-01-04", None, 11),
        ("historical", "shop", "merged", "2026-01-01", "2026-01-02", None),
    ]

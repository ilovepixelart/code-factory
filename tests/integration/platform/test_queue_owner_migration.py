"""Keep already-visible owner actions across the scheduler routing migration."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from code_factory.platform.config import Settings
from code_factory.platform.db.migrate import alembic_config, create_migration_engine


async def test_existing_refusals_retain_owner_routing(
    serve_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODE_FACTORY_DB_SCHEMA", serve_env["CODE_FACTORY_DB_SCHEMA"])
    config = alembic_config()
    engine = create_migration_engine(Settings(_env_file=None))
    try:
        await asyncio.to_thread(command.downgrade, config, "c3e7ff157a61")
        async with engine.begin() as conn:
            await conn.execute(
                text("""
                WITH seeded AS (
                    INSERT INTO tickets (repository, title)
                    VALUES ('sample', 'not started: check credentials'), ('sample', 'slot occupied')
                    RETURNING number, title
                )
                INSERT INTO follower_queue_plan (ticket_number, note, planned_at)
                SELECT number, title, now() FROM seeded
            """)
            )
        await asyncio.to_thread(command.upgrade, config, "head")
        async with engine.connect() as conn:
            rows = await conn.execute(text("SELECT note, requires_owner FROM follower_queue_plan"))
            assert not await conn.scalar(
                text("SELECT bool_or(waiting_for_capacity) FROM follower_queue_plan")
            )
            assert dict(rows.all()) == {
                "not started: check credentials": True,
                "slot occupied": False,
            }
    finally:
        await engine.dispose()

"""Recover unambiguous historical owner entries without losing competing inputs."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from code_factory.platform.config import Settings
from code_factory.platform.db.migrate import alembic_config, create_migration_engine


def test_owner_time_recovery(serve_env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODE_FACTORY_DB_SCHEMA", serve_env["CODE_FACTORY_DB_SCHEMA"])
    settings = Settings(_env_file=None)
    config = alembic_config()

    async def seed() -> None:
        engine = create_migration_engine(settings)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("""
                    INSERT INTO factory_owner_time VALUES
                    ('CF-01','a',15,25), ('CF-001','a',15,25),
                    ('CF-01','b',15,25), ('CF-001','b',15,50),
                    ('CF-01','c',15,25), ('CF-1','c',30,75)
                """)
                )
        finally:
            await engine.dispose()

    async def check() -> None:
        engine = create_migration_engine(settings)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text("""
                    SELECT ticket_id,pull_url,active_minutes,hourly_rate_usd
                    FROM factory_owner_time ORDER BY ticket_id,pull_url
                """)
                )
                assert rows.all() == [
                    ("CF-001", "a", 15, 25),
                    ("CF-001", "b", 15, 50),
                    ("CF-01", "a", 15, 25),
                    ("CF-01", "b", 15, 25),
                    ("CF-01", "c", 15, 25),
                    ("CF-1", "a", 15, 25),
                    ("CF-1", "c", 30, 75),
                ]
        finally:
            await engine.dispose()

    command.downgrade(config, "b9c1a2e63df8")
    asyncio.run(seed())
    command.upgrade(config, "head")
    asyncio.run(check())

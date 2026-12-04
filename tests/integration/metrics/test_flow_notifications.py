"""A metrics refresh wakes Flow readers only when the displayed facts change."""

import asyncio
import json

import asyncpg

from code_factory.platform.config import Settings


async def test_branch_cut_refresh_only_signals_a_changed_fact(
    serve_env: dict[str, str], settings: Settings
) -> None:
    schema = serve_env["CODE_FACTORY_DB_SCHEMA"]
    conn = await asyncpg.connect(
        settings.database_url.get_secret_value().replace("+asyncpg", "", 1),
        server_settings={"search_path": schema},
    )
    frames: asyncio.Queue[str] = asyncio.Queue()
    try:
        channel = await conn.fetchval("SELECT 'factory_live_' || md5(current_schema())")
        await conn.add_listener(channel, lambda _c, _p, _name, data: frames.put_nowait(data))
        await conn.execute(
            "INSERT INTO metrics_branch_cuts (repository, branch, refreshed_at) "
            "VALUES ('sample', 'feature', now())"
        )
        assert json.loads(await asyncio.wait_for(frames.get(), 3))["group"] == "flow"
        await conn.execute("UPDATE metrics_branch_cuts SET refreshed_at = now()")
        await conn.execute("SELECT pg_notify($1, 'barrier')", channel)
        assert await asyncio.wait_for(frames.get(), 3) == "barrier"
        await conn.execute("UPDATE metrics_branch_cuts SET cut_at = now()")
        assert json.loads(await asyncio.wait_for(frames.get(), 3))["group"] == "flow"
    finally:
        await conn.close()

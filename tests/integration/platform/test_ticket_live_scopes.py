"""The keys carried by committed ticket-scoped changes on the actual live channel."""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import asyncpg

from code_factory.platform.config import Settings


@asynccontextmanager
async def live_frames(
    settings: Settings, schema: str
) -> AsyncGenerator[tuple[asyncpg.Connection, asyncio.Queue[str]]]:
    conn = await asyncpg.connect(
        settings.database_url.get_secret_value().replace("+asyncpg", "", 1),
        server_settings={"search_path": schema},
    )
    assert isinstance(conn, asyncpg.Connection)
    frames: asyncio.Queue[str] = asyncio.Queue()
    try:
        channel = await conn.fetchval("SELECT 'factory_live_' || md5(current_schema())")
        await conn.add_listener(channel, lambda _c, _p, _name, data: frames.put_nowait(data))
        yield conn, frames
    finally:
        await conn.close()


async def test_preview_insert_update_and_delete_notify_the_owner(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        number = await conn.fetchval(
            "INSERT INTO tickets (repository, title) VALUES ('sample', 'Preview') RETURNING number"
        )
        assert json.loads(await asyncio.wait_for(frames.get(), 3))["group"] == "tickets"
        expected = {
            "type": "views",
            "group": "tickets",
            "ticket": f"CF-{number}",
            "preview_repository": "sample",
        }
        for statement in (
            (
                "INSERT INTO run_previews (ticket_id, repository, pgid, pgid_started_at, port, "
                "started_at) VALUES ($1, 'sample', 4242, now(), 5001, now())"
            ),
            "UPDATE run_previews SET port = 5002 WHERE ticket_id = $1",
            "DELETE FROM run_previews WHERE ticket_id = $1",
        ):
            await conn.execute(statement, number)
            assert json.loads(await asyncio.wait_for(frames.get(), 3)) == expected

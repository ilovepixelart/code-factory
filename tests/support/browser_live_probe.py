"""Exercise transport recovery and session expiry inside one disposable browser schema."""

import asyncio
import hashlib
import os
import re
import sys

import asyncpg
import pytest
import websockets
from websockets.exceptions import InvalidStatus
from websockets.typing import Origin

from database_guard import assert_test_database

TICKET_WRITES = {
    "rename": """
        UPDATE tickets SET title = 'Renamed live ticket' WHERE number = 1
    """,
    "stage": """
        INSERT INTO stage_declarations (ticket_number, stage, at)
        VALUES (1, 'build', now()) ON CONFLICT (ticket_number)
        DO UPDATE SET stage = 'build', at = now()
    """,
    "run": """
        INSERT INTO runs (id, repository, ticket_id, ticket_key, stage, started_at)
        VALUES ('browser-live-run', 'sample', 1, 'CF-1', 'build', now())
    """,
    "check": """
        INSERT INTO check_runs (repository, subject, scope, commit, state, contained,
            owner, requested_by, queued_at, beat_at)
        VALUES ('sample', 'CF-1', 'fast', 'abc', 'queued', 'none',
            'sample', 'browser test', now(), now())
    """,
}


async def rollback_benchmark(connection: asyncpg.Connection) -> None:
    transaction = connection.transaction()
    await transaction.start()
    changed = await connection.execute(
        "UPDATE eval_records SET model = 'rolled-back-model' WHERE receipt = 'first'"
    )
    assert changed == "UPDATE 1"
    await transaction.rollback()
    # The committed marker travels on the same connection after the rollback.
    await connection.execute(
        "SELECT pg_notify('factory_live_' || md5(current_schema()), "
        """'{"type":"views","group":"archive"}')"""
    )


async def main(action: str, origin: str, session: str) -> None:
    url = os.environ["CODE_FACTORY_DATABASE_URL"]
    schema = os.environ["CODE_FACTORY_DB_SCHEMA"]
    assert_test_database(url)
    if not re.fullmatch(r"e2e_[0-9a-f]{12}", schema):
        raise ValueError("expected a disposable browser schema")
    endpoint = origin.replace("http:", "ws:", 1) + "/api/live"

    if action in TICKET_WRITES or action in {"interrupt", "disconnect", "benchmark-rollback"}:
        connection = await asyncpg.connect(
            url.replace("+asyncpg", "", 1), server_settings={"search_path": schema}
        )
        try:
            if action == "benchmark-rollback":
                await rollback_benchmark(connection)
                return
            if action in TICKET_WRITES:
                await connection.execute(TICKET_WRITES[action])
                return
            channel = (
                "factory_live_" + hashlib.md5(schema.encode(), usedforsecurity=False).hexdigest()
            )
            name = ("code_factory_sessions_listen_" + channel)[:63]
            async with connection.transaction():
                if action == "interrupt":
                    await connection.execute("""
                    INSERT INTO talk_questions (ticket_number, text, asked_by, created_at)
                    VALUES (1, 'Missed while the listener was down?', 'recovery test', now())
                """)
                rows = await connection.fetch(
                    "select pg_terminate_backend(pid) from pg_stat_activity "
                    "where application_name = $1",
                    name,
                )
                assert len(rows) == 1
                assert rows[0][0]
        finally:
            await connection.close()
        return

    async def refused(token: str, site: str) -> None:
        handshake = websockets.connect(
            endpoint,
            origin=Origin(site),
            additional_headers={"Cookie": f"code_factory_owner={token}"},
        )
        with pytest.raises(InvalidStatus) as caught:
            async with handshake:
                pass  # Exit the context cleanly if the server unexpectedly accepts.
        assert caught.value.response.status_code == 403

    if action == "reply":
        await refused(session, origin)
        return

    await refused(session, "http://localhost:1")
    await refused("a" * 64, origin)
    headers = {"Cookie": f"code_factory_owner={session}"}
    async with websockets.connect(
        endpoint, origin=Origin(origin), additional_headers=headers
    ) as socket:
        assert await socket.recv() == '{"type":"ready"}'
        connection = await asyncpg.connect(url.replace("+asyncpg", "", 1))
        try:
            await connection.execute("select set_config('search_path', $1, false)", schema)
            updated = await connection.execute(
                "update auth_tokens set expires_at = now() where digest = $1",
                hashlib.sha256(session.encode()).hexdigest(),
            )
            assert updated == "UPDATE 1"
        finally:
            await connection.close()
        await asyncio.wait_for(socket.wait_closed(), timeout=20)
        assert socket.close_code == 1008

    await refused(session, origin)


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))

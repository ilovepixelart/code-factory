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


async def test_link_reassignment_refreshes_old_and_new_endpoints(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        rows = await conn.fetch(
            "INSERT INTO tickets (repository, title) SELECT 'sample', title "
            "FROM unnest(ARRAY['Child','First parent','Second parent']) t(title) RETURNING number"
        )
        child, first, second = [row["number"] for row in rows]
        for _ in rows:
            await asyncio.wait_for(frames.get(), 3)
        for sql, args, affected in (
            (
                (
                    "INSERT INTO ticket_links (ticket_number, kind, linked_number) "
                    "VALUES ($1, 'parent', $2)"
                ),
                (child, first),
                {child, first},
            ),
            (
                "UPDATE ticket_links SET linked_number = $2 WHERE ticket_number = $1",
                (child, second),
                {child, first, second},
            ),
            ("DELETE FROM ticket_links WHERE ticket_number = $1", (child,), {child, second}),
        ):
            await conn.execute(sql, *args)
            events = [json.loads(await asyncio.wait_for(frames.get(), 3)) for _ in affected]
            assert {event["ticket"] for event in events} == {f"CF-{n}" for n in affected}


async def test_check_run_events_follow_subject_changes(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):

        async def next_subject() -> str | None:
            while True:
                event = json.loads(await asyncio.wait_for(frames.get(), 3))
                if event["group"] == "checks":
                    ticket = event["ticket"]
                    assert ticket is None or isinstance(ticket, str)
                    return ticket

        run = await conn.fetchval(
            "INSERT INTO check_runs (repository, subject, scope, commit, state, contained, "
            "owner, requested_by, queued_at, beat_at) VALUES ('sample', 'CF-10', 'fast', 'abc', "
            "'queued', 'none', 'alice', 'bob', now(), now()) RETURNING id"
        )
        assert await next_subject() == "CF-10"
        await conn.execute("UPDATE check_runs SET subject = 'main' WHERE id = $1", run)
        assert {await next_subject(), await next_subject()} == {"CF-10", None}
        await conn.execute("DELETE FROM check_runs WHERE id = $1", run)
        assert await next_subject() is None


async def test_stage_moves_notify_the_ticket(serve_env: dict[str, str], settings: Settings) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        number = await conn.fetchval(
            "INSERT INTO tickets (repository, title) VALUES ('sample', 'Move') RETURNING number"
        )
        for statement in (
            "INSERT INTO stage_declarations (ticket_number, stage, at) VALUES ($1, 'spec', now())",
            "UPDATE stage_declarations SET stage = 'build' WHERE ticket_number = $1",
            "DELETE FROM stage_declarations WHERE ticket_number = $1",
        ):
            await conn.execute(statement, number)
            while True:
                event = json.loads(await asyncio.wait_for(frames.get(), 3))
                if event["group"] == "work":
                    break
            assert event["ticket"] == f"CF-{number}"


async def test_run_work_targets_owner_until_repository_spend_changes(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        number = await conn.fetchval(
            "INSERT INTO tickets (repository, title) VALUES ('sample', 'Run') RETURNING number"
        )
        ticket = f"CF-{number}"
        await conn.execute(
            "INSERT INTO runs (id, repository, ticket_id, ticket_key, stage, started_at) "
            "VALUES ('r-scope', 'sample', $1, $2, 'build', now())",
            number,
            ticket,
        )
        for statement, expected in (
            (None, ticket),
            ("UPDATE runs SET exit_code = 0 WHERE id = 'r-scope'", ticket),
            ("UPDATE runs SET cost = 2 WHERE id = 'r-scope'", None),
            ("DELETE FROM runs WHERE id = 'r-scope'", None),
        ):
            if statement:
                await conn.execute(statement)
            while True:
                event = json.loads(await asyncio.wait_for(frames.get(), 3))
                if event.get("group") == "work":
                    break
            assert event["ticket"] == expected


async def test_verify_work_reports_both_owners_and_unassigned_changes(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        run = await conn.fetchval(
            "INSERT INTO check_verify_runs (repository, release, at, exit_code, log_path)"
            " VALUES ('sample', '1.2.3', now(), 0, '') RETURNING id"
        )
        for statement, args, affected in (
            (None, (), {None}),
            (
                "UPDATE check_verify_runs SET ticket_id = $2 WHERE id = $1",
                (run, "CF-11"),
                {None, "CF-11"},
            ),
            (
                "UPDATE check_verify_runs SET ticket_id = $2 WHERE id = $1",
                (run, "CF-12"),
                {"CF-11", "CF-12"},
            ),
            ("DELETE FROM check_verify_runs WHERE id = $1", (run,), {"CF-12"}),
        ):
            if statement:
                await conn.execute(statement, *args)
            owners = set()
            while owners != affected:
                frame = json.loads(await asyncio.wait_for(frames.get(), 3))
                if frame.get("group") == "work":
                    assert frame["ticket"] in affected
                    owners.add(frame["ticket"])


async def test_queue_plan_notifies_the_queued_ticket(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        ticket = await conn.fetchval(
            "INSERT INTO tickets (repository, title) VALUES ('sample', 'Queue') RETURNING number"
        )
        await conn.execute(
            "INSERT INTO follower_queue_plan (ticket_number, planned_at) VALUES ($1, now())", ticket
        )
        while True:
            frame = json.loads(await asyncio.wait_for(frames.get(), 3))
            if frame.get("group") == "work":
                break
        assert frame["ticket"] == f"CF-{ticket}"


async def test_lease_run_uses_its_parent_ticket(
    serve_env: dict[str, str], settings: Settings
) -> None:
    async with live_frames(settings, serve_env["CODE_FACTORY_DB_SCHEMA"]) as (conn, frames):
        ticket = await conn.fetchval(
            "INSERT INTO tickets (repository, title) VALUES ('sample', 'Claim') RETURNING number"
        )
        lease = await conn.fetchval(
            "INSERT INTO team_leases (ticket_number, agent, claimed_at, beat_at)"
            " VALUES ($1, '', now(), now()) RETURNING id",
            ticket,
        )
        for sql in (
            None,
            "INSERT INTO team_lease_runs (lease_id, run_id) VALUES ($1, 'lease-run')",
            "DELETE FROM team_leases WHERE id = $1",
        ):
            if sql:
                await conn.execute(sql, lease)
            while True:
                event = json.loads(await asyncio.wait_for(frames.get(), 3))
                if event.get("group") == "work":
                    break
            assert event["ticket"] == f"CF-{ticket}"

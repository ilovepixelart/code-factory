"""Concurrent named boards recover an active batch and accept more work after restart."""

import asyncio
import os
import shlex
import subprocess
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import asyncpg
import pytest
from test_build_review import board_env, executable
from test_queued_check_restart import board
from test_serve import COMMAND, free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, git, make_repo

pytestmark = pytest.mark.usefixtures("fixed_checkout")

NAMES = ("alice", "bob", "charlie")
CONFIG = "[agents]\nsandbox=false\nslots=3\nship=false\n"
RUNS = """select id, ticket_id, factory_id, stage, worktree, pid, exit_code, settled_at, halted
          from runs order by ticket_id"""


@dataclass
class Installation:
    root: Path
    port: int
    env: dict[str, str]
    process: subprocess.Popen[str]

    def restart(self, stack: ExitStack) -> None:
        """Crash only this test board. Its agent must survive until released."""
        self.process.kill()
        self.process.wait(timeout=10)
        self.process = stack.enter_context(board(self.env, self.port))


def _start_boards(
    stack: ExitStack, base: Path, serve_env: dict[str, str], *, config: str = CONFIG
) -> dict[str, Installation]:
    boards = {}
    origin = base / NAMES[0] / "trial-origin.git"
    for name in NAMES:
        root = base / name
        root.mkdir()
        if name == NAMES[0]:
            repo = make_repo(root, "trial")
            commit(repo, "Set concurrency", **{".code-factory/config.toml": config})
            git(repo, "push", "origin", "main")
        else:
            git(root, "clone", "-q", str(origin), "trial")
        executable(
            root / "claude",
            f"""pwd >> {shlex.quote(str(root / "launches"))}
case "$*" in
    *"Spec recovery."*) echo recovery >> {shlex.quote(str(base / "handoffs"))} ;;
esac
remaining=900
while [ "$remaining" -gt 0 ]; do
    remaining=$((remaining - 1))
    if [ -f {shlex.quote(str(base / "release"))} ]; then exit 0; fi
    sleep 0.1
done
exit 99
""",
        )
        port = free_port()
        env = {**board_env(serve_env, root, port), "CODE_FACTORY_FACTORY_ID": name}
        subprocess.check_call(  # noqa: S603  # installed project CLI and a temporary checkout
            [COMMAND, "track", str(root / "trial")], env=env
        )
        boards[name] = Installation(root, port, env, stack.enter_context(board(env, port)))
    return boards


def _launches(base: Path) -> list[str]:
    return sorted(
        line for path in base.glob("*/launches") for line in path.read_text().splitlines()
    )


async def _wait_for_batch(
    conn: asyncpg.Connection, base: Path, total: int, *, settled: bool
) -> list[asyncpg.Record]:
    async with asyncio.timeout(60):
        while True:
            rows = cast("list[asyncpg.Record]", await conn.fetch(RUNS))
            launches = _launches(base)
            assert len(rows) <= total
            assert len(launches) <= total
            if (
                len(rows) == len(launches) == total
                and all(row["pid"] for row in rows)
                and (not settled or all(row["settled_at"] for row in rows))
            ):
                assert len({row["ticket_id"] for row in rows}) == total
                assert sorted(row["worktree"] for row in rows) == launches
                return rows[-len(NAMES) :]
            await asyncio.sleep(0.2)


async def _exercise(
    conn: asyncpg.Connection, base: Path, serve_env: dict[str, str], batches: int
) -> None:
    await conn.executemany(
        """insert into agents(factory_id,position,name,runtime,roles)
           values($1,1,'writer','claude',array['spec'])""",
        [(name,) for name in NAMES],
    )
    release = base / "release"
    with ExitStack() as stack:
        boards = _start_boards(stack, base, serve_env)
        stack.callback(release.touch)
        for index in range(batches):
            release.unlink(missing_ok=True)
            total = (index + 1) * len(NAMES)
            await conn.execute(
                """with created as (
                    insert into tickets(repository,title)
                    select 'trial','Spec '||i from generate_series(1,$1::int) i returning number
                ) insert into stage_declarations(ticket_number,stage,at)
                  select number,'spec',now() from created""",
                len(NAMES),
            )
            active = await _wait_for_batch(conn, base, total, settled=False)
            assert {row["factory_id"] for row in active} == set(NAMES)
            for row in active:
                assert row["stage"] == "spec"
                assert row["pid"]
                assert row["exit_code"] is None
                owner = boards[row["factory_id"]]
                assert Path(row["worktree"]).is_relative_to(owner.root / "trial")
            assert await conn.fetchval("select count(*) from team_leases") == len(NAMES)
            if index == (batches - 1) // 2:
                boards[active[0]["factory_id"]].restart(stack)
            # The stand-in makes no spec. Prevent the next legitimate attempt before it exits.
            await conn.execute("update tickets set blocked='One attempt' where not archived")
            release.touch()
            done = await _wait_for_batch(conn, base, total, settled=True)
            assert [row["id"] for row in done] == [row["id"] for row in active]
            assert all(row["exit_code"] == 0 and not row["halted"] for row in done), [
                dict(row) for row in done
            ]
            assert all(item.process.poll() is None for item in boards.values())
            assert not await conn.fetchval("select count(*) from team_leases")
            assert not await conn.fetchval(
                "select count(*) from auth_tokens where kind='run' and revoked_at is null"
            )
            await conn.execute("update tickets set archived=true where not archived")


@pytest.mark.timeout(900)
async def test_shared_dispatch_recovers_and_runs_the_next_batch(
    settings: Settings, tmp_path: Path, serve_env: dict[str, str]
) -> None:
    batches = int(os.environ.get("CODE_FACTORY_TEST_BATCHES", "2"))
    assert batches >= 2
    url = connection_url(settings).set(drivername="postgresql")
    conn = await asyncpg.connect(
        url.render_as_string(hide_password=False),
        server_settings={"search_path": serve_env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await _exercise(conn, tmp_path, serve_env, batches)
    finally:
        await conn.close()


@pytest.mark.timeout(120)
async def test_empty_spec_attempts_pause_across_boards_until_new_input(
    settings: Settings, tmp_path: Path, serve_env: dict[str, str]
) -> None:
    url = connection_url(settings).set(drivername="postgresql")
    conn = await asyncpg.connect(
        url.render_as_string(hide_password=False),
        server_settings={"search_path": serve_env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        with ExitStack() as stack:
            _start_boards(stack, tmp_path, serve_env)
            (tmp_path / "release").touch()
            await conn.execute(
                """insert into tickets(repository,title) values('trial','Empty Spec');
                   insert into stage_declarations(ticket_number,stage,at) values(1,'spec',now())"""
            )
            async with asyncio.timeout(60):
                while True:
                    launches = _launches(tmp_path)
                    assert len(launches) <= 2
                    paused = await conn.fetchval(
                        """select count(*) from follower_queue_plan where ticket_number=1
                           and requires_owner and note like '%Spec%'"""
                    )
                    if paused == len(NAMES):
                        break
                    await asyncio.sleep(0.2)
            assert len(launches) == 2
            assert (tmp_path / "handoffs").read_text().splitlines() == ["recovery"]
            await conn.execute(
                "update tickets set title='Clarified Spec',updated_at=now() where number=1"
            )
            async with asyncio.timeout(30):
                while len(_launches(tmp_path)) == 2:  # noqa: ASYNC110
                    await asyncio.sleep(0.2)
            await conn.execute("update tickets set blocked='Test complete' where number=1")
            await _wait_for_resumed_run(conn)
            assert len(_launches(tmp_path)) == 3
            assert (tmp_path / "handoffs").read_text().splitlines() == ["recovery"]
    finally:
        await conn.close()


async def _wait_for_resumed_run(conn: asyncpg.Connection) -> None:
    async with asyncio.timeout(30):
        while True:
            settled = await conn.fetchval("select count(*) from runs where settled_at is not null")
            if settled >= 3:
                return
            await asyncio.sleep(0.2)


@pytest.mark.timeout(120)
async def test_zero_retries_holds_the_ticket_across_all_boards(
    settings: Settings, tmp_path: Path, serve_env: dict[str, str]
) -> None:
    url = connection_url(settings).set(drivername="postgresql")
    conn = await asyncpg.connect(
        url.render_as_string(hide_password=False),
        server_settings={"search_path": serve_env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        with ExitStack() as stack:
            _start_boards(stack, tmp_path, serve_env, config=CONFIG + "ticket_retries=0\n")
            (tmp_path / "release").touch()
            await conn.execute(
                """insert into tickets(repository,title) values('trial','Budget');
                   insert into stage_declarations(ticket_number,stage,at) values(1,'spec',now())"""
            )
            try:
                async with asyncio.timeout(60):
                    while True:
                        assert len(_launches(tmp_path)) <= 1
                        held = await conn.fetchval(
                            """select count(*) from follower_queue_plan where ticket_number=1
                               and requires_owner
                               and note like 'ticket retry budget exceeded for Spec %'
                               and note like '%ticket_retries to at least 1 %'"""
                        )
                        if held == len(NAMES):
                            break
                        await asyncio.sleep(0.2)
            except TimeoutError as error:
                error.add_note(str(await conn.fetch(RUNS)))
                error.add_note(str(await conn.fetch("select * from follower_queue_plan")))
                raise
            assert len(_launches(tmp_path)) == 1
            assert not await conn.fetchval("select count(*) from team_leases")
            await conn.execute(
                """insert into tickets(repository,title) values('trial','Next eligible');
                   insert into stage_declarations(ticket_number,stage,at) values(2,'spec',now())"""
            )
            rows = await _wait_for_batch(conn, tmp_path, 2, settled=True)
            assert [row["ticket_id"] for row in rows] == [1, 2]
            assert not await conn.fetchval("select count(*) from team_leases")
    finally:
        await conn.close()

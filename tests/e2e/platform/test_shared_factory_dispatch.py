"""A second served Factory can automatically start work using its own checkout and CLI."""

import asyncio
import shlex
import subprocess
from pathlib import Path

import asyncpg
import pytest
from test_build_review import board_env, executable
from test_queued_check_restart import board
from test_serve import COMMAND, free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, make_repo


@pytest.mark.timeout(90)
async def test_peer_with_the_checkout_runs_the_shared_ticket(
    settings: Settings, tmp_path: Path, serve_env: dict[str, str]
) -> None:
    alice, bob = tmp_path / "alice", tmp_path / "bob"
    alice.mkdir()
    bob.mkdir()
    repo = make_repo(bob, "trial")
    commit(
        repo,
        "Set local agent policy",
        **{".code-factory/config.toml": "[agents]\nsandbox=false\nship=false\n"},
    )
    marker, release = bob / "started", bob / "finish"
    executable(
        bob / "claude",
        f"pwd >> {shlex.quote(str(marker))}\n"
        f"while [ ! -f {shlex.quote(str(release))} ]; do sleep 0.1; done\n",
    )
    first, second = free_port(), free_port()
    alice_env = {**board_env(serve_env, alice, first), "CODE_FACTORY_FACTORY_ID": "alice"}
    bob_env = {**board_env(serve_env, bob, second), "CODE_FACTORY_FACTORY_ID": "bob"}
    url = connection_url(settings).set(drivername="postgresql")
    conn = await asyncpg.connect(
        url.render_as_string(hide_password=False),
        server_settings={"search_path": serve_env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        with board(alice_env, first):
            await asyncio.to_thread(
                subprocess.check_call, [COMMAND, "track", str(repo)], env=bob_env
            )
            with board(bob_env, second):
                await conn.execute(
                    "insert into tickets(repository,title) values('trial','Write a spec');"
                    "insert into stage_declarations(ticket_number,stage,at) values(1,'spec',now())"
                )
                try:
                    async with asyncio.timeout(30):
                        while not marker.exists():  # noqa: ASYNC110 -- external CLI writes the marker
                            await asyncio.sleep(0.1)
                    rows = await conn.fetch("select factory_id,stage,worktree from runs")
                    assert [(r["factory_id"], r["stage"]) for r in rows] == [("bob", "spec")]
                    assert Path(rows[0]["worktree"]).is_relative_to(repo)
                    assert marker.read_text().splitlines() == [rows[0]["worktree"]]
                finally:
                    release.touch()
    finally:
        await conn.close()

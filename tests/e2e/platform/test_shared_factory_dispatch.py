"""A second served Factory can automatically start work using its own checkout and CLI."""

import asyncio
import json
import shlex
import subprocess
import sys
from contextlib import AsyncExitStack
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_build_review import board_env, executable, scalar_until
from test_queued_check_restart import board
from test_serve import COMMAND, free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, make_repo

AGENT = """
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path

import httpx

response = httpx.post(
    os.environ["CODE_FACTORY_URL"].rstrip("/") + "/api/hooks/permission",
    headers={"Authorization": "Bearer " + os.environ["CODE_FACTORY_MCP_TOKEN"]},
    json={"tool_name": "TeamFixtureTool", "tool_input": {}},
    timeout=40,
)
response.raise_for_status()
Path(sys.argv[1]).write_text(response.json()["output"])
"""


async def answer_from_peer(env: dict[str, str], port: int, request_id: str) -> None:
    base = f"http://127.0.0.1:{port}"
    link = await asyncio.to_thread(
        subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
    )
    assert isinstance(link, str)
    async with httpx.AsyncClient(base_url=base, headers={"Origin": base}) as client:
        assert (await client.get(link.splitlines()[0])).status_code == 303
        response = await client.post(f"/api/permissions/{request_id}/deny")
        assert response.is_success, response.text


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
    agent, answer = bob / "agent.py", bob / "answer.json"
    agent.write_text(AGENT)
    executable(
        bob / "claude",
        f"pwd >> {shlex.quote(str(marker))}\n"
        f"{shlex.quote(sys.executable)} {shlex.quote(str(agent))} {shlex.quote(str(answer))}\n"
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
                    request_id = await scalar_until(
                        conn,
                        "select id from permission_requests "
                        "where factory_id='bob' and status='pending'",
                    )
                    await answer_from_peer(alice_env, first, request_id)
                    async with asyncio.timeout(15):
                        while not answer.exists():  # noqa: ASYNC110 -- external hook returns to agent
                            await asyncio.sleep(0.1)
                    decision = json.loads(answer.read_text())["hookSpecificOutput"]["decision"]
                    assert decision["behavior"] == "deny"
                    rows = await conn.fetch("select factory_id,stage,worktree from runs")
                    assert [(r["factory_id"], r["stage"]) for r in rows] == [("bob", "spec")]
                    assert Path(rows[0]["worktree"]).is_relative_to(repo)
                    assert marker.read_text().splitlines() == [rows[0]["worktree"]]
                finally:
                    release.touch()
    finally:
        await conn.close()


@pytest.mark.timeout(90)
async def test_two_boards_replace_an_archived_jira_source_once(
    tmp_path: Path, serve_env: dict[str, str]
) -> None:

    async with AsyncExitStack() as stack:
        clients = []
        for name in ("alice", "bob"):
            home = tmp_path / name
            home.mkdir()
            repo = make_repo(home, "trial")
            port = free_port()
            env = {**board_env(serve_env, home, port), "CODE_FACTORY_FACTORY_ID": name}
            await asyncio.to_thread(subprocess.check_call, [COMMAND, "track", str(repo)], env=env)
            stack.enter_context(board(env, port))
            base = f"http://127.0.0.1:{port}"
            client = await stack.enter_async_context(
                httpx.AsyncClient(base_url=base, headers={"Origin": base}, timeout=20)
            )
            link = await asyncio.to_thread(
                subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
            )
            assert isinstance(link, str)
            assert (await client.get(link.splitlines()[0])).status_code == 303
            clients.append(client)

        body = {
            "repository": "trial",
            "title": "Original",
            "source": "https://example.atlassian.net/browse/SI-965",
        }
        created = await clients[0].post("/api/tickets", json=body)
        assert created.status_code == 201, created.text
        old = created.json()["id"]
        archived = await clients[0].patch(f"/api/tickets/trial/{old}", json={"archived": "true"})
        assert archived.status_code == 200, archived.text
        fresh = {**body, "source_action": "replace", "source_ticket": old, "title": "New"}
        results = await asyncio.gather(*(c.post("/api/tickets", json=fresh) for c in clients))
        assert sorted(r.status_code for r in results) == [201, 409], [r.text for r in results]

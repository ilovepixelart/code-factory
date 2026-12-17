"""One board create request must suffice, including a failed first implementation."""

import asyncio
import shlex
import subprocess
import sys
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_build_review import board_env, executable
from test_queued_check_restart import board
from test_review_merge import REVIEW
from test_serve import COMMAND, free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, git, make_repo

SPEC = r"""
import asyncio
import os
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

async def spec():
    transport = StreamableHttpTransport(os.environ["CODE_FACTORY_URL"] + "/mcp",
        headers={"Authorization": "Bearer " + os.environ["CODE_FACTORY_MCP_TOKEN"]})
    async with Client(transport) as client:
        await client.call_tool("write_document", {"name":"requirements","content":
            "## Requirements\n\n| ID | Requirement | Named check |\n|---|---|---|\n"
            "| R1 | The label reads Shipping. | test_label |\n"})
        await client.call_tool("write_document", {"name":"spec","content":
            "## Blast radius\n\nOnly the local shipping label changes.\n"})
asyncio.run(spec())
"""


def _scripted_agent(tmp_path: Path) -> None:
    (tmp_path / "spec.py").write_text(SPEC)
    (tmp_path / "review.py").write_text(REVIEW)
    root = shlex.quote(str(tmp_path))
    python = shlex.quote(sys.executable)
    executable(
        tmp_path / "claude",
        f"""
if [ ! -f test_label.py ]; then
    {python} {root}/spec.py
    cat > test_label.py <<'TEST'
import unittest
from label import label

class Test(unittest.TestCase):
    def test_label(self):
        self.assertEqual(label, "Shipping")
TEST
    git add test_label.py
elif [ ! -f label.py ]; then
    echo 'label = "Broken"' > label.py
    git add label.py
elif grep -q Broken label.py; then
    echo 'label = "Shipping"' > label.py
    git add label.py
else
    exec {python} {root}/review.py
fi
git -c user.name=Pilot -c user.email=pilot@example.test commit -qm 'Update label'
""",
    )


@pytest.mark.timeout(240)
async def test_manual_ticket_reaches_local_review_after_failed_check(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo = make_repo(tmp_path, "trial")
    git(repo, "remote", "remove", "origin")
    config = """[agents]
ship = false
review = true
sandbox = false
[checks]
command = "python3 -m unittest test_label"
"""
    initial = commit(repo, "Local pilot", **{".code-factory/config.toml": config})
    (repo / ".git/shallow").write_text(initial + "\n")
    _scripted_agent(tmp_path)
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    base = f"http://127.0.0.1:{port}"
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await conn.execute("insert into repositories(name,path) values('trial',$1)", str(repo))
        await conn.execute("""insert into agents(factory_id,position,name,runtime,roles) values
           ('',1,'writer','claude',array['spec','build']),
           ('',2,'checker','claude',array['review'])""")
        with board(env, port):
            async with httpx.AsyncClient(base_url=base, headers={"Origin": base}, timeout=40) as c:
                link = await asyncio.to_thread(
                    subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
                )
                assert isinstance(link, str)
                assert (await c.get(link.splitlines()[0])).status_code == 303
                response = await c.post(
                    "/api/tickets",
                    json={
                        "repository": "trial",
                        "title": "Make the label read Shipping",
                        "description": "Cover the shipping label with test_label.",
                    },
                )
                assert response.status_code == 201, response.text
                ticket = response.json()["id"]
                for _ in range(125):
                    rows = await conn.fetch(
                        "select stage,exit_code from runs order by started_at",
                    )
                    if rows and tuple(rows[-1]) == ("review", 0):
                        break
                    await asyncio.sleep(1)
                page = (await c.get(response.headers["location"])).json()
                assert [tuple(r) for r in rows] == [
                    ("spec", 0),
                    ("build", 0),
                    ("build", 0),
                    ("review", 0),
                ], (rows, page["card"].get("queue"), page["card"].get("hold"))
                assert page["card"]["stage"] == "review"
                assert git(repo, "rev-parse", "main") == initial
                assert git(repo, "remote") == ""
                assert (
                    git(repo, "show", f"ticket/{ticket.lower()}:label.py") == 'label = "Shipping"'
                )
                verdicts = await conn.fetch(
                    "select verdict from check_runs where subject=$1 order by id", ticket
                )
                assert [r["verdict"] for r in verdicts] == ["failed", "passed"]
    finally:
        await conn.close()


@pytest.mark.timeout(360)
async def test_primary_first_package_progresses_after_failed_gate(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    """Three real repositories, one board request and a deterministic offline agent."""
    _scripted_agent(tmp_path)
    names = ["backend", "gateway", "frontend"]
    initial = {}
    for name in names:
        root = make_repo(tmp_path, name)
        git(root, "remote", "remove", "origin")
        initial[name] = commit(
            root,
            "Initial",
            **{
                ".code-factory/config.toml": """[agents]
ship=false
review=true
sandbox=false
[checks]
command="python3 -m unittest test_label"
"""
            },
        )
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    base = f"http://127.0.0.1:{port}"
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        for name in names:
            await conn.execute(
                "insert into repositories(name,path) values($1,$2)", name, str(tmp_path / name)
            )
        await conn.execute("""insert into agents(factory_id,position,name,runtime,roles) values
           ('',1,'writer','claude',array['spec','build']),
           ('',2,'checker','claude',array['review'])""")
        with board(env, port):
            async with httpx.AsyncClient(base_url=base, headers={"Origin": base}, timeout=40) as c:
                link = await asyncio.to_thread(
                    subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
                )
                assert isinstance(link, str)
                assert (await c.get(link.splitlines()[0])).status_code == 303
                response = await c.post(
                    "/api/ticket-groups",
                    json={
                        "repositories": names,
                        "primary_first": True,
                        "title": "Share the Shipping label",
                        "description": "Cover the shipping label with test_label.",
                    },
                )
                assert response.status_code == 201
                items = response.json()["tickets"]
                for _ in range(280):
                    count = await conn.fetchval(
                        "select count(*) from runs where stage='review' and exit_code=0"
                    )
                    if count == 3:
                        break
                    await asyncio.sleep(1)
                primary = items[0]["id"]
                passed = await conn.fetchval(
                    "select min(finished_at) from check_runs where subject=$1 and verdict='passed'",
                    primary,
                )
                assert passed is not None
                for item in items:
                    name = item["repository"]
                    ticket = item["id"]
                    page = (await c.get(f"/api/tickets/{name}/{ticket}")).json()
                    assert page["card"]["stage"] == "review", page["card"].get("queue")
                    if ticket != primary:
                        started = await conn.fetchval(
                            "select min(started_at) from runs where repository=$1", name
                        )
                        assert started >= passed
                    repo = tmp_path / name
                    assert git(repo, "remote") == ""
                    assert git(repo, "rev-parse", "main") == initial[name]
                    assert (
                        git(repo, "show", f"ticket/{ticket.lower()}:label.py")
                        == 'label = "Shipping"'
                    )
                assert count == 3
    finally:
        await conn.close()

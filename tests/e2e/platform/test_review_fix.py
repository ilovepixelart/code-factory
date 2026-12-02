"""Drive a review return and its repair through actual agent processes and the board MCP."""

import shlex
import sys
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_build_review import TICKET, board_env, executable, project, scalar_until, start_build
from test_queued_check_restart import board
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url

AGENT = """
import asyncio
import os
import subprocess
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

async def run():
    work = Path("work.txt")
    transport = StreamableHttpTransport(
        os.environ["CODE_FACTORY_URL"].rstrip("/") + "/mcp",
        headers={"Authorization": "Bearer " + os.environ["CODE_FACTORY_MCP_TOKEN"]},
    )
    async with Client(transport) as client:
        if not work.exists():
            work.write_text("draft")
        elif "-review-" in Path.cwd().name:
            if work.read_text() == "draft":
                await client.call_tool("submit_review", {
                    "verdict": "changes", "summary": "Incomplete export",
                    "findings": [{"severity":"blocker", "text":"Missing export header",
                                  "path":"work.txt", "line":1}],
                })
            else:
                activity = await client.call_tool("list_activity", {"kinds": ["finding"]})
                assert "Missing export header" in str(activity.data)
                assert work.read_text() == "Export header"
                await client.call_tool("submit_review", {"verdict":"pass","summary":"F1 fixed"})
            return
        else:
            activity = await client.call_tool("list_activity", {"kinds": ["finding"]})
            assert "Missing export header" in str(activity.data)
            work.write_text("Export header")
        subprocess.run(["git", "add", "work.txt"], check=True)
        subprocess.run(["git", "-c", "user.name=Builder", "-c", "user.email=builder@example.test",
                        "commit", "-qm", "Update export"], check=True)

asyncio.run(run())
"""


@pytest.mark.timeout(160)
async def test_review_finding_survives_restart_after_repair_check(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo, config = project(tmp_path)
    (repo / ".code-factory/config.toml").write_text(config)
    agent = tmp_path / "agent.py"
    agent.write_text(AGENT)
    executable(tmp_path / "claude", f"exec {shlex.quote(sys.executable)} {shlex.quote(str(agent))}")
    gate = tmp_path / "verify"
    root = shlex.quote(str(tmp_path))
    executable(
        gate,
        f"""
test -f work.txt
if [ "$(cat work.txt)" = "Export header" ]; then
    while [ ! -f {root}/release-check ]; do sleep 0.1; done
fi
""",
    )
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    base = f"http://127.0.0.1:{port}"
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await conn.execute("insert into repositories(name,path) values('trial',$1)", str(repo))
        await conn.execute(
            "insert into tickets(repository,title,branch) "
            "values('trial','Export audit','ticket/cf-1')"
        )
        async with httpx.AsyncClient(base_url=base, headers={"Origin": base}) as client:
            with board(env, port):
                await start_build(client, env)
                await scalar_until(conn, "select id from review_verdicts where outcome='returned'")
                await scalar_until(
                    conn,
                    "select note from follower_queue_plan "
                    "where note like 'Review waits for required checks%' and not requires_owner",
                )
                assert await conn.fetchval("select count(*) from runs where stage='review'") == 1
                config_file = repo / ".code-factory/config.toml"
                config_file.write_text(config.replace("review = true", "review = false"))
                (tmp_path / "release-check").touch()
                await scalar_until(
                    conn,
                    "select max(id) from check_runs where verdict='passed' having count(*) >= 2",
                )
            config_file.write_text(config)
            with board(env, port):
                await scalar_until(conn, "select id from review_verdicts where outcome='passed'")
                page = (await client.get(TICKET)).json()
                assert page["check"]["exit_code"] == 0
                runs = await conn.fetch(
                    "select id, stage, head, started_at from runs order by started_at"
                )
                assert [row["stage"] for row in runs] == ["build", "review", "build", "review"]
                assert page["check"]["commit"] == runs[-1]["head"] != runs[1]["head"]
                assert page["check"]["producer_run_ids"] == [runs[2]["id"]]
                checks = await conn.fetch(
                    'select "commit", finished_at from check_runs '
                    "where subject='CF-1' and verdict='passed' order by id"
                )
                assert [check["commit"] for check in checks] == [runs[1]["head"], runs[3]["head"]]
                assert checks[-1]["finished_at"] <= runs[3]["started_at"]
                findings = (await client.get(TICKET + "/findings")).json()["findings"]
                assert [(f["id"], f["state"]) for f in findings] == [("F1", "fixed")]
    finally:
        (tmp_path / "release-check").touch()
        await conn.close()

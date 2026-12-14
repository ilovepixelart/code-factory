"""The owner approves a displayed SHA through the served board, including after a crash."""

import asyncio
import os
import shlex
import sys
from contextlib import ExitStack
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_build_review import TICKET, board_env, executable, project, scalar_until, start_build
from test_queued_check_restart import board
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, git

FORGE = """
import json
import subprocess
import sys
import time
from pathlib import Path

root = Path(__file__).parent
url = "https://example.org/pull/1"
origin = root / "trial-origin.git"
def git(*args):
    return subprocess.check_output(["git", "-C", str(origin), *args], text=True).strip()
head = git("rev-parse", "ticket/cf-1") if sys.argv[2] in {"view", "merge"} else ""
if sys.argv[2] == "list":
    print("[]")
elif sys.argv[2] == "create":
    print(url)
elif sys.argv[2] == "view":
    merged = (root / "accepted").exists()
    print(json.dumps(dict(url=url, state="MERGED" if merged else "OPEN", headRefOid=head,
        baseRefName="main", mergeStateStatus="CLEAN", statusCheckRollup=[])))
elif sys.argv[2] == "merge":
    assert sys.argv[3:] == [url, "--merge", "--match-head-commit", head]
    git("update-ref", "refs/heads/main", head)
    with (root / "accepted").open("a") as log:
        print(head, file=log)
    while (root / "interrupt").exists():
        time.sleep(0.05)
else:
    sys.exit(1)
"""

REVIEW = """
import asyncio
import os
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
async def review():
    transport = StreamableHttpTransport(os.environ["CODE_FACTORY_URL"] + "/mcp",
        headers={"Authorization": "Bearer " + os.environ["CODE_FACTORY_MCP_TOKEN"]})
    async with Client(transport) as client:
        await client.call_tool("submit_review", {"verdict":"pass","summary":"Checked the export."})
asyncio.run(review())
"""


def setup_project(root: Path, *, automatic: bool = False) -> Path:
    repo, config = project(root, automatic=automatic)
    (repo / ".code-factory/config.toml").write_text(config)
    python = shlex.quote(sys.executable)
    for name, script in [("forge", FORGE), ("review", REVIEW)]:
        (root / f"{name}.py").write_text(script)
    executable(root / "gh", f'exec {python} {shlex.quote(str(root / "forge.py"))} "$@"')
    executable(
        root / "claude",
        f"""
if [ -f work.txt ]; then exec {python} {shlex.quote(str(root / "review.py"))}; fi
echo export > work.txt
git add work.txt
git -c user.name=Builder -c user.email=builder@example.test commit -qm export
""",
    )
    return repo


async def assert_stale_approval(
    repo: Path, conn: asyncpg.Connection, client: httpx.AsyncClient, head: str, tmp_path: Path
) -> None:
    git(repo, "checkout", "-q", "ticket/cf-1")
    replacement = commit(repo, "Revise export", **{"work.txt": "Revised export\n"})
    git(repo, "checkout", "-q", "main")
    await scalar_until(conn, "select head from delivery_pulls where head=$1", replacement)
    refused = await client.post(TICKET + "/merge", json={"expected_head": head})
    assert refused.status_code == 409
    assert "approve its current commit" in refused.text
    current = (await client.get(TICKET)).json()
    assert current["card"]["pull"]["head"] == replacement
    assert current["merge_receipt"]["reviewed"] == head
    assert "approved" not in current["merge_receipt"]
    assert not (tmp_path / "accepted").exists()


@pytest.mark.parametrize("scenario", ["ordinary", "replacement", "restart"])
@pytest.mark.timeout(150)
async def test_owner_merges_only_the_commit_seen_on_the_board(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings, scenario: str
) -> None:
    repo = setup_project(tmp_path)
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
        async with httpx.AsyncClient(base_url=base, headers={"Origin": base}, timeout=60) as client:
            with ExitStack() as stack:
                stack.enter_context(board(env, port))
                await start_build(client, env)
                head = await scalar_until(
                    conn, "select head from review_verdicts where outcome='passed'"
                )
                page = (await client.get(TICKET)).json()
                assert page["card"]["pull"]["head"] == page["check"]["commit"] == head
                if scenario == "replacement":
                    await assert_stale_approval(repo, conn, client, head, tmp_path)
                    return
                if scenario == "restart":
                    (tmp_path / "interrupt").touch()
                merging = asyncio.create_task(
                    client.post(TICKET + "/merge", json={"expected_head": head})
                )
                if scenario == "restart":
                    async with asyncio.timeout(30):
                        while True:
                            if await asyncio.to_thread((tmp_path / "accepted").exists):
                                break
                            await asyncio.sleep(0.1)
                    stack.close()
                    (tmp_path / "interrupt").unlink()
                    with pytest.raises(httpx.TransportError):
                        await merging
                    stack.enter_context(board(env, port))
                else:
                    assert (await merging).status_code == 200
                await scalar_until(
                    conn, "select head from delivery_events where kind='merged_pull_request'"
                )
                async with asyncio.timeout(20):
                    while True:
                        landed = (await client.get(TICKET)).json()
                        if landed["current_stage"] == "merged" and "merged" in landed.get(
                            "merge_receipt", {}
                        ):
                            break
                        await asyncio.sleep(0.1)
                assert landed["merge_receipt"] == dict.fromkeys(
                    ["checked", "reviewed", "approved", "merged"], head
                )
                assert (tmp_path / "accepted").read_text().splitlines() == [head]
                assert git(tmp_path / "trial-origin.git", "rev-parse", "main") == head
                assert (
                    await conn.fetchval(
                        "select head from delivery_events where kind='merge_started'"
                    )
                    == head
                )
    finally:
        (tmp_path / "interrupt").unlink(missing_ok=True)
        await conn.close()


async def seed_complete_spec(conn: asyncpg.Connection, repo: Path) -> None:
    await conn.execute("insert into repositories(name,path) values('trial',$1)", str(repo))
    await conn.execute(
        """insert into tickets(repository,title,branch)
           values('trial','Export audit','ticket/cf-1')"""
    )
    await conn.execute(
        """insert into ticket_documents(ticket_number,name,body)
           values (1,'requirements',$1),(1,'spec',$2)""",
        "## Requirements\n\n| ID | Requirement | Named check |\n"
        "|---|---|---|\n| CF-1-R1 | Write work.txt | verify |\n",
        "## Blast radius\n\nOnly work.txt changes.",
    )


async def verified_merge(conn: asyncpg.Connection, repo: Path, initial: str) -> str:
    tmp_path = repo.parent
    head = await scalar_until(
        conn, "select head from delivery_events where kind='merged_pull_request'"
    )
    assert git(tmp_path / "trial-origin.git", "rev-parse", "main") == head
    assert git(repo, "rev-parse", f"{head}^") == initial
    assert git(repo, "show", f"{head}:work.txt") == "export"
    assert (tmp_path / "accepted").read_text().splitlines() == [head]
    assert (tmp_path / "checks").read_text().splitlines() == [head]
    assert await conn.fetchval("select head from review_verdicts where outcome='passed'") == head
    assert await conn.fetchval("select count(*) from talk_questions") == 0
    return head


@pytest.mark.timeout(420)
@pytest.mark.usefixtures("fixed_checkout")
async def test_complete_spec_merges_checked_head_without_owner(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo = setup_project(tmp_path, automatic=True)
    cold = os.environ.get("CODE_FACTORY_TEST_COLD_SETUP") == "1"
    if cold:
        path = repo / ".code-factory/config.toml"
        path.write_text(
            path.read_text()
            + 'setup_timeout = 340\nsetup = "if test ! -f work.txt; then sleep 300; fi"\n'
        )
    initial = git(repo, "rev-parse", "main")
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await seed_complete_spec(conn, repo)
        with board(env, port):
            if cold:
                await scalar_until(conn, "select id from runs limit 1", limit_s=355)
                events = await conn.fetch(
                    "select kind from ticket_activity where kind like 'setup.%' order by id"
                )
                assert [r["kind"] for r in events] == ["setup.started", "setup.finished"]
            await verified_merge(conn, repo, initial)
            rows = await conn.fetch("select stage,exit_code from runs order by started_at")
            assert [tuple(row) for row in rows] == [("build", 0), ("review", 0)]
    finally:
        await conn.close()

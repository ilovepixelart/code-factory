"""Build-to-Review through a served board, a bare Git remote and local CLI substitutes."""

import asyncio
import json
import shlex
import subprocess
from contextlib import ExitStack
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_queued_check_restart import board
from test_serve import COMMAND, free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, git, make_repo

TICKET = "/api/tickets/trial/CF-1"


def executable(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\nset -eu\n" + body)
    path.chmod(0o755)


def project(root: Path, *, automatic: bool = False) -> tuple[Path, str]:
    repo = make_repo(root, "trial")
    directory = shlex.quote(str(root))
    executable(
        root / "claude",
        f"""
if [ ! -f work.txt ]; then
    echo build >> {directory}/launches
    echo built > work.txt
    git add work.txt
    git -c user.name=Builder -c user.email=builder@example.test commit -qm 'Build ticket'
else
    echo review >> {directory}/launches
    while [ ! -f {directory}/end-review ]; do sleep 0.1; done
fi
""",
    )
    executable(
        root / "gh",
        """
case "$1 $2" in
    'pr list') echo '[]' ;;
    'pr create') echo https://example.org/pull/1 ;;
    'pr view')
        head=$(git rev-parse origin/ticket/cf-1)
        echo '{"url":"https://example.org/pull/1","state":"OPEN",'
        echo '"baseRefName":"main","headRefOid":"'"$head"'"}'
        ;;
    *) exit 1 ;;
esac
""",
    )
    executable(
        root / "verify",
        f"""
git rev-parse HEAD >> {directory}/checks
while [ -f replacement.txt ] && [ ! -f {directory}/allow-check ]; do sleep 0.1; done
test -f work.txt
""",
    )
    config = f"""[checks]
command = "verify"
[agents]
sandbox = false
ship = true
review = true
merge_approval = {str(not automatic).lower()}
"""
    commit(repo, "Configure handoff", **{".code-factory/config.toml": config})
    git(repo, "push", "origin", "main")
    git(repo, "branch", "ticket/cf-1")
    (repo / ".code-factory/config.toml").write_text(config.replace("ship = true", "ship = false"))
    return repo, config


def replace_build(repo: Path, config: str) -> str:
    git(repo, "checkout", "-q", "ticket/cf-1")
    (repo / ".code-factory/config.toml").write_text(config)
    expected = commit(repo, "Revise output", **{"replacement.txt": "new"})
    git(repo, "checkout", "-q", "main")
    return expected


async def scalar_until(conn: asyncpg.Connection, sql: str, *args: str, limit_s: float = 40) -> str:
    async with asyncio.timeout(limit_s):
        while True:
            if (value := await conn.fetchval(sql, *args)) is not None:
                return str(value)
            await asyncio.sleep(0.1)


def board_env(serve_env: dict[str, str], tmp_path: Path, port: int) -> dict[str, str]:
    return {
        **serve_env,
        "PATH": f"{tmp_path}:{serve_env['PATH']}",
        "CODE_FACTORY_PORT": str(port),
        "CODE_FACTORY_FOLLOWER_SECONDS": "0.4",
        "CODE_FACTORY_DELIVERY_SECONDS": "0.4",
        **{
            f"CODE_FACTORY_{k}_DIR": str(tmp_path / k.lower()) for k in ("STATE", "RUN", "RELEASES")
        },
    }


async def verify_handoff_trace(
    conn: asyncpg.Connection, head: str, builder: str, reviewer: str
) -> str:
    row = await conn.fetchrow(
        """
        select b.started_at as built_from, b.ended_at as built_to,
               c.id as check_id, c.finished_at as green, d.at as shipped,
               r.started_at as reviewed
        from runs b, check_runs c, delivery_events d, runs r
        where b.id=$1 and r.id=$2 and r.head=$3 and c."commit"=$3
          and c.subject='CF-1' and c.verdict='passed'
          and d.kind='pull_request' and d.head=$3
        """,
        builder,
        reviewer,
        head,
    )
    assert row is not None
    assert row["built_from"] <= row["built_to"] <= row["green"] <= row["shipped"] <= row["reviewed"]
    return json.dumps(
        {"builder": builder, "head": head, "reviewer": reviewer, **dict(row)}, default=str
    )


async def assert_launches(path: Path) -> None:
    async with asyncio.timeout(15):
        while True:
            launches = (await asyncio.to_thread(path.read_text)).splitlines()
            if "review" in launches:
                break
            await asyncio.sleep(0.1)
    assert launches == ["build", "review"]


async def start_build(client: httpx.AsyncClient, env: dict[str, str]) -> None:
    link = await asyncio.to_thread(
        subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
    )
    assert isinstance(link, str)
    assert (await client.get(link.splitlines()[0])).status_code == 303
    response = await client.post(TICKET + "/runs")
    assert response.status_code in {201, 409}, response.text


async def handoff_page(client: httpx.AsyncClient) -> httpx.Response:
    """The process ID can be recorded before the stage observer publishes the handoff."""
    async with asyncio.timeout(5):
        while True:
            response = await client.get(TICKET)
            response.raise_for_status()
            if response.json()["card"]["stage"] != "build":
                return response
            await asyncio.sleep(0.1)


async def assert_replacement_waits_for_its_check(client: httpx.AsyncClient, head: str) -> None:
    page = (await client.get(TICKET)).json()
    assert page["card"]["stage"] == "build"
    assert page["checking_head"] == head
    assert page["card"]["head"] == head
    assert page["card"]["check"] is None
    assert page["check"] is None
    assert page["summary"]["gate"] is None
    assert not page["runs"]


@pytest.mark.parametrize("scenario", ["ordinary", "restart", "new-head"])
@pytest.mark.timeout(100)
async def test_checked_build_dispatches_one_reviewer(
    serve_env: dict[str, str],
    tmp_path: Path,
    settings: Settings,
    scenario: str,
) -> None:
    repo, config = project(tmp_path)
    # This scenario tests published review. With shipping off, a green local commit
    # can already trigger review, including just before the restart below.
    settings_file = repo / ".code-factory/config.toml"
    settings_file.write_text(
        config.replace("ship = true", "ship = false").replace("review = true", "review = false")
    )
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = board_env(serve_env, tmp_path, port)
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
            with ExitStack() as stack:
                stack.enter_context(board(env, port))
                await start_build(client, env)
                built = await scalar_until(
                    conn,
                    """select "commit" from check_runs
                    where subject='CF-1' and verdict='passed' and state='finished'""",
                )
                page = (await client.get(TICKET)).json()
                builder = await conn.fetchrow(
                    "select id, started_at, ended_at from runs where stage='build'"
                )
                assert builder is not None
                assert page["check"]["producer_run_ids"] == [builder["id"]]
                assert built == git(repo, "rev-parse", "ticket/cf-1")
                expected = built
                if scenario != "ordinary":
                    stack.close()
                if scenario == "new-head":
                    expected = replace_build(repo, config)
                assert not await conn.fetchval(
                    "select exists(select 1 from runs where stage='review')"
                )
                settings_file.write_text(config)
                if scenario != "ordinary":
                    stack.enter_context(board(env, port))
                if scenario == "new-head":
                    await scalar_until(
                        conn,
                        """select id from check_runs where subject='CF-1'
                        and "commit"=$1 and state='running'""",
                        expected,
                    )
                    await assert_replacement_waits_for_its_check(client, expected)
                    (tmp_path / "allow-check").touch()
                await scalar_until(
                    conn, "select id from runs where stage='review' and pid is not null"
                )
                page = (await handoff_page(client)).json()
                assert page["card"]["stage"] == "review"
                assert page["check"]["commit"] == expected
                (reviewer,) = page["runs"]
                activity = next(
                    item for item in page["activity"] if item.get("run") == reviewer["id"]
                )
                assert activity["head"] == expected
                (tmp_path / "handoff.json").write_text(
                    await verify_handoff_trace(conn, expected, builder["id"], reviewer["id"])
                )
                assert (tmp_path / "checks").read_text().splitlines() == (
                    [built, expected] if scenario == "new-head" else [built]
                )
                await assert_launches(tmp_path / "launches")
    finally:
        (tmp_path / "end-review").touch()
        (tmp_path / "allow-check").touch()
        await conn.close()


@pytest.mark.timeout(100)
@pytest.mark.usefixtures("fixed_checkout")
async def test_unverified_build_recovers_with_a_committed_change(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo, _ = project(tmp_path)
    directory = shlex.quote(str(tmp_path))
    executable(
        tmp_path / "claude",
        f"""
if [ ! -f {directory}/first ]; then
    echo partial > work.txt
    touch {directory}/first
    exit 0
fi
test "$(cat work.txt)" = partial || exit 2
case "$*" in
    *"Build recovery."*) echo recovered >> work.txt ;;
    *) exit 1 ;;
esac
git add work.txt
git -c user.name=Builder -c user.email=builder@example.test commit -qm 'Recover build'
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
            "values('trial','Recover audit','ticket/cf-1')"
        )
        async with httpx.AsyncClient(base_url=base, headers={"Origin": base}) as client:
            with board(env, port):
                await start_build(client, env)
                await conn.execute(
                    """insert into ticket_documents(ticket_number,name,body)
                       values (1,'requirements',$1),(1,'spec',$2)""",
                    "## Requirements\n\n| ID | Requirement | Named check |\n"
                    "|---|---|---|\n| CF-1-R1 | Write work.txt | verify |\n",
                    "## Blast radius\n\nOnly work.txt changes.",
                )
                head = await scalar_until(
                    conn,
                    """select "commit" from check_runs
                    where subject='CF-1' and verdict='passed' and state='finished'""",
                )
                assert git(repo, "show", f"{head}:work.txt") == "partial\nrecovered"
                rows = await conn.fetch(
                    "select exit_code from runs where stage='build' order by started_at"
                )
                assert [row["exit_code"] for row in rows] == [-257, 0]
    finally:
        await conn.close()

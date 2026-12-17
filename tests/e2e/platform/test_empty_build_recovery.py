"""Check that a second empty Build changes the next recovery instructions."""

import asyncio
import json
import sys
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_build_review import board_env, executable, scalar_until, start_build
from test_queued_check_restart import board
from test_review_merge import seed_complete_spec, setup_project
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import git


@pytest.mark.parametrize("manual", [False, True])
@pytest.mark.timeout(150)
async def test_empty_builds_trigger_focused_check(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings, manual: bool
) -> None:
    repo = setup_project(tmp_path, automatic=not manual)
    (repo / ".code-factory/config.toml").write_text(f"""[checks]
command = 'grep -qx recovered work.txt'
[agents]
sandbox = {str(not manual).lower()}
ticket_retries = {5 if manual else 2}
""")
    executable(
        tmp_path / "claude",
        """
case "$*" in
    *"Two consecutive attempts"*) ;;
    *) exit 0 ;;
esac
echo recovered > work.txt
git add work.txt
git -c user.name=Builder -c user.email=builder@example.test commit -qm recovered
""",
    )
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await seed_complete_spec(conn, repo)
        if manual:
            await seed_history(conn, git(repo, "rev-parse", "ticket/cf-1"))
        with board(env, port):
            if manual:
                base = f"http://127.0.0.1:{port}"
                async with httpx.AsyncClient(
                    base_url=base, headers={"Origin": base}, timeout=60
                ) as client:
                    await start_build(client, env)
            head = await scalar_until(
                conn, "select \"commit\" from check_runs where verdict='passed'", limit_s=105
            )
        assert git(repo, "show", f"{head}:work.txt") == "recovered"
        rows = await conn.fetch(
            "select id,exit_code from runs where stage='build' order by started_at"
        )
        assert [row["exit_code"] for row in rows] == ([101] * 3 if manual else []) + [-257, -257, 0]
        events = await conn.fetch("""select data->>'run', data->>'retry_of' from ticket_activity
            where kind='run.started' and data->>'recovery_strategy'='diagnose'""")
        assert [tuple(row) for row in events] == [
            (rows[-1]["id"], None if manual else rows[1]["id"])
        ]
        scope = await conn.fetchval(
            """select scope from check_runs where verdict='passed' limit 1"""
        )
        await verify_measurement(env, scope, manual)
    finally:
        await conn.close()


async def seed_history(conn: asyncpg.Connection, head: str) -> None:
    # Reach the automatic failure cap so only the owner can start the next run.
    await conn.execute(
        """insert into runs
        (id,ticket_id,ticket_key,repository,stage,head,commits,exit_code,started_at,ended_at,settled_at)
        select 'previous' || n,1,'CF-1','trial','build',$1,ARRAY[]::text[],
               case when n<=2 then -257 else 101 end,
               now()-n*interval '1 minute',now()-n*interval '1 minute'+interval '1 second',
               now()-n*interval '1 minute'+interval '2 seconds'
        from generate_series(1,5) n""",
        head,
    )


async def verify_measurement(env: dict[str, str], scope: str, manual: bool) -> None:
    script = Path(__file__).parents[3] / "scripts/factory_baseline.py"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script),
        "trial",
        "--scope",
        scope,
        env=env,
        stdout=asyncio.subprocess.PIPE,
    )
    output, _ = await process.communicate()
    assert process.returncode == 0
    recovery = json.loads(output)["build_recovery"]
    expected = ["diagnose"] if manual else ["diagnose", "inspect"]
    assert sorted(r["strategy"] for r in recovery) == expected
    by_strategy = {r["strategy"]: r for r in recovery}
    if not manual:
        inspection = by_strategy["inspect"]
        assert inspection["linked"] is True
        assert inspection["empty_again"] == 1
        assert inspection["verified_rate"] is None
    row = by_strategy["diagnose"]
    assert row["verified_rate"] == 1
    assert row["linked"] is not manual
    assert row["passed"] == 1
    assert row["unverified_again"] == 0

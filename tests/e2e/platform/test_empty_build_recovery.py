"""Check that a second empty Build changes the next recovery instructions."""

from pathlib import Path

import asyncpg
import pytest
from test_build_review import board_env, executable, scalar_until
from test_queued_check_restart import board
from test_review_merge import seed_complete_spec, setup_project
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import git


@pytest.mark.timeout(150)
async def test_empty_builds_trigger_focused_check(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo = setup_project(tmp_path, automatic=True)
    (repo / ".code-factory/config.toml").write_text("""[checks]
command = 'grep -qx recovered work.txt'
[agents]
sandbox = true
ticket_retries = 2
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
        with board(env, port):
            head = await scalar_until(
                conn, "select \"commit\" from check_runs where verdict='passed'", limit_s=105
            )
        assert git(repo, "show", f"{head}:work.txt") == "recovered"
        rows = await conn.fetch(
            "select id,exit_code from runs where stage='build' order by started_at"
        )
        assert [row["exit_code"] for row in rows] == [-257, -257, 0]
        events = await conn.fetch("""select data->>'run', data->>'retry_of' from ticket_activity
            where kind='run.started' and data->>'recovery_strategy'='diagnose'""")
        assert [tuple(row) for row in events] == [(rows[2]["id"], rows[1]["id"])]
    finally:
        await conn.close()

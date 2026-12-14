"""A repair and its formatter commit must both precede the independent review."""

import shlex
import sys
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


@pytest.mark.parametrize("repair", ["fixed", "stillbroken"])
@pytest.mark.timeout(180)
async def test_quality_repair_checks_and_reviews_the_formatted_commit(
    serve_env: dict[str, str],
    tmp_path: Path,
    settings: Settings,
    repair: str,
) -> None:
    repo = setup_project(tmp_path, automatic=True)
    (repo / ".code-factory/config.toml").write_text("""[checks]
format = 'tr a-z A-Z < work.txt > tmp && mv tmp work.txt'
format_check = 'grep -Eq "^[A-Z]+$" work.txt'
lint = 'grep -q FIXED work.txt || { echo "lint: expected FIXED"; exit 1; }'
typecheck = 'test -s work.txt'
command = 'test -f work.txt'
coverage = 'grep -qx FIXED work.txt'
[agents]
sandbox = true
ship = true
review = true
fix_rounds = 1
merge_approval = false
""")
    executable(
        tmp_path / "claude",
        f"""
case "$PWD" in
    *-review-*) exec {shlex.quote(sys.executable)} {shlex.quote(str(tmp_path / "review.py"))} ;;
esac
if test -e work.txt; then
    echo "$*" | grep -q 'lint: expected FIXED'
    echo {repair} > work.txt
else
    echo broken > work.txt
fi
git add work.txt
git -c user.name=Builder -c user.email=builder@example.test commit -qm repair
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
            if repair == "stillbroken":
                await scalar_until(
                    conn, "select head from fix_halts where reason='ci'", limit_s=110
                )
                assert await conn.fetchval("select count(*) from runs") == 2
                assert (
                    await conn.fetchval("select count(*) from check_runs where verdict='failed'")
                    == 2
                )
                assert not (tmp_path / "accepted").exists()
                assert not await conn.fetchval("select count(*) from review_verdicts")
                return
            head = await scalar_until(
                conn,
                "select head from delivery_events where kind='merged_pull_request'",
                limit_s=110,
            )
        assert git(tmp_path / "trial-origin.git", "rev-parse", "main") == head
        assert git(repo, "show", f"{head}:work.txt") == "FIXED"
        assert git(repo, "show", f"{head}^:work.txt") == "fixed"
        attempts = await conn.fetch('select "commit",verdict from check_runs order by id')
        assert [tuple(row) for row in attempts] == [
            (git(repo, "rev-parse", f"{head}~2"), "failed"),
            (head, "passed"),
        ]
        assert (
            await conn.fetchval("select head from review_verdicts where outcome='passed'") == head
        )
        assert await conn.fetchval("select count(*) from runs where stage='review'") == 1
        assert await conn.fetchval("select count(*) from talk_questions") == 0
    finally:
        await conn.close()

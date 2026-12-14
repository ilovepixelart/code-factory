"""Compare one and two retries on the same scripted review return."""

import shlex
import sys
from pathlib import Path

import asyncpg
import pytest
from test_build_review import board_env, executable, scalar_until
from test_queued_check_restart import board
from test_review_fix import AGENT
from test_review_merge import seed_complete_spec, setup_project
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import git


@pytest.mark.usefixtures("fixed_checkout")
@pytest.mark.parametrize("limit", [1, 2])
@pytest.mark.timeout(180)
async def test_review_return_budget(
    serve_env: dict[str, str],
    tmp_path: Path,
    settings: Settings,
    limit: int,
    request: pytest.FixtureRequest,
) -> None:
    repo = setup_project(tmp_path, automatic=True)
    (repo / ".code-factory/config.toml").write_text(f"""[checks]
command = 'test -s work.txt'
[agents]
sandbox = true
ship = true
review = true
merge_approval = false
ticket_retries = {limit}
""")
    agent = tmp_path / "agent.py"
    agent.write_text(AGENT)
    executable(tmp_path / "claude", f"exec {shlex.quote(sys.executable)} {shlex.quote(str(agent))}")
    origin = tmp_path / "trial-origin.git"
    initial = git(origin, "rev-parse", "main")
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await seed_complete_spec(conn, repo)
        with board(env, port):
            await scalar_until(
                conn,
                "select max(id) from check_runs where verdict='passed' having count(*) >= 2",
                limit_s=110,
            )
            if limit == 1:
                await scalar_until(
                    conn,
                    "select note from follower_queue_plan where requires_owner "
                    "and note like 'ticket retry budget exceeded%'",
                )
            else:
                await scalar_until(
                    conn, "select head from delivery_events where kind='merged_pull_request'"
                )
        checks = await conn.fetch('select "commit" from check_runs order by id')
        draft, repaired = (row["commit"] for row in checks)
        assert git(repo, "show", f"{draft}:work.txt") == "draft"
        assert git(repo, "show", f"{repaired}:work.txt") == "Export header"
        reviews = await conn.fetch("select head,outcome from review_verdicts order by id")
        assert len(reviews) == limit
        assert reviews[0]["head"] == draft
        assert reviews[0]["outcome"] != "passed"
        if limit == 1:
            assert not (tmp_path / "accepted").exists()
            assert git(origin, "rev-parse", "main") == initial
        else:
            assert tuple(reviews[-1]) == (repaired, "passed")
            assert git(origin, "rev-parse", "main") == repaired
        request.node.user_properties.extend(
            [
                ("ticket_retries", limit),
                ("reviews", len(reviews)),
                ("result", "held" if limit == 1 else "merged"),
            ]
        )
    finally:
        await conn.close()

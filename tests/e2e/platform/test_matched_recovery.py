"""Offline paired recovery trial with the real scheduler and two eligible builders."""

import shlex
from pathlib import Path

import asyncpg
import pytest
from test_build_review import board_env, executable
from test_queued_check_restart import board
from test_review_merge import seed_complete_spec, setup_project, verified_merge
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import git


@pytest.mark.usefixtures("fixed_checkout")
@pytest.mark.parametrize("escalate", [False, True])
@pytest.mark.timeout(120)
async def test_matched_recovery(
    escalate: bool,
    request: pytest.FixtureRequest,
    serve_env: dict[str, str],
    tmp_path: Path,
    settings: Settings,
) -> None:
    repo = setup_project(tmp_path, automatic=True)
    initial = git(repo, "rev-parse", "main")
    config = repo / ".code-factory/config.toml"
    config.write_text(config.read_text() + f"escalate = {str(escalate).lower()}\n")
    cli = tmp_path / "claude"
    marker = shlex.quote(str(tmp_path / "first"))
    executable(cli, f"if [ ! -f {marker} ]; then touch {marker}; exit 0; fi\n" + cli.read_text())
    port = free_port()
    env = board_env(serve_env, tmp_path, port)
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await seed_complete_spec(conn, repo)
        await conn.execute(
            """insert into agents(factory_id,position,name,runtime,roles) values
               ('',1,'first','claude',array['build']),
               ('',2,'second','claude',array['build']),
               ('',3,'checker','claude',array['review'])"""
        )
        with board(env, port):
            head = await verified_merge(conn, repo, initial)
            rows = await conn.fetch("select stage,exit_code,agent from runs order by started_at")
            assert [tuple(row) for row in rows] == [
                ("build", -257, "first"),
                ("build", 0, "second" if escalate else "first"),
                ("review", 0, "checker"),
            ]
            request.node.user_properties.extend(
                [
                    ("merged_head", head),
                    ("questions", 0),
                    ("owner_restarts", 0),
                    ("retry_agent", rows[1]["agent"]),
                    ("factory", "local"),
                ]
            )
    finally:
        await conn.close()

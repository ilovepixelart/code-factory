"""Offline paired recovery trial with the real scheduler and two eligible builders."""

import shlex
from pathlib import Path

import asyncpg
import pytest
from test_build_review import board_env, executable, scalar_until
from test_queued_check_restart import board
from test_review_merge import setup_project
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import ENV, git


@pytest.fixture(autouse=True)
def fixed_start(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setitem(ENV, key, "2024-01-01T00:00:00Z")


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
    request.node.user_properties.append(("initial", initial))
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
        await conn.execute(
            """insert into agents(factory_id,position,name,runtime,roles) values
               ('',1,'first','claude',array['build']),
               ('',2,'second','claude',array['build']),
               ('',3,'checker','claude',array['review'])"""
        )
        with board(env, port):
            head = await scalar_until(
                conn, "select head from delivery_events where kind='merged_pull_request'"
            )
            assert git(tmp_path / "trial-origin.git", "rev-parse", "main") == head
            assert git(repo, "rev-parse", f"{head}^") == initial
            assert git(repo, "show", f"{head}:work.txt") == "export"
            assert (tmp_path / "accepted").read_text().splitlines() == [head]
            assert (tmp_path / "checks").read_text().splitlines() == [head]
            assert (
                await conn.fetchval("select head from review_verdicts where outcome='passed'")
                == head
            )
            rows = await conn.fetch("select stage,exit_code,agent from runs order by started_at")
            assert [tuple(row) for row in rows] == [
                ("build", -257, "first"),
                ("build", 0, "second" if escalate else "first"),
                ("review", 0, "checker"),
            ]
            assert await conn.fetchval("select count(*) from talk_questions") == 0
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

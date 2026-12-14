"""A Jira-linked frontend ticket with an offline install reaches a draft on the expected branch."""

import asyncio
import shlex
import shutil
from pathlib import Path

import asyncpg
import pytest
from test_build_review import board_env, executable, project, scalar_until
from test_queued_check_restart import board
from test_review_merge import seed_complete_spec
from test_serve import free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from code_factory.platform.programs import find_path
from git_support import commit, git
from private_registry import fetch

BRANCH = "factory/DEMO-42-search"


@pytest.mark.timeout(130)
async def test_jira_ticket_builds_with_private_packages_and_opens_a_draft(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo, config = project(tmp_path)
    trusted = await find_path((repo, tmp_path / "state"))
    assert trusted
    assert shutil.which("pnpm", path=trusted) is not None, "pnpm unavailable on setup PATH"
    await asyncio.to_thread(fetch, tmp_path, repo, tmp_path / "state")
    config = config.replace("sandbox = false", "sandbox = true").replace(
        'command = "verify"',
        'command = "test -f work.txt && test -f node_modules/@example/widget/index.js"',
    )
    config += """
setup = "pnpm install --offline --frozen-lockfile"
allowed_domains = []
[forge]
draft = true
branch_prefix = "factory"
"""
    initial = commit(
        repo,
        "Configure the pilot",
        **{".code-factory/config.toml": config, ".gitignore": "node_modules/\n"},
    )
    git(repo, "push", "origin", "main")
    draft = tmp_path / "draft"
    executable(
        tmp_path / "claude",
        f"""
test -f node_modules/@example/widget/index.js
# The first run accepts the supplied spec. Only Build should change the checkout.
if mkdir {shlex.quote(str(tmp_path / "spec-seen"))} 2>/dev/null; then exit 0; fi
echo export > work.txt
git add work.txt
git -c user.name=Builder -c user.email=builder@example.test commit -qm export
""",
    )
    executable(
        tmp_path / "gh",
        f"""
case "$1 $2" in
    'pr list') echo '[]' ;;
    'pr create')
        printf '%s\\n' "$@" > {shlex.quote(str(draft))}
        echo https://example.org/pull/1 ;;
    'pr view')
        head=$(git rev-parse origin/{BRANCH})
        echo '{{"url":"https://example.org/pull/1","state":"OPEN","isDraft":true,'
        echo '"baseRefName":"main","headRefOid":"'"$head"'"}}' ;;
    *) exit 1 ;;
esac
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
        await conn.execute(
            "update tickets set branch='',title='Search',source=$1 where number=1",
            "https://example.atlassian.net/browse/DEMO-42",
        )
        with board(env, port):
            head = await draft_head(conn, tmp_path)
            assert (
                await conn.fetchval('select verdict from check_runs where "commit"=$1', head)
                == "passed"
            )
            assert draft.read_text().splitlines()[:7] == [
                "pr",
                "create",
                "--draft",
                "--head",
                BRANCH,
                "--base",
                "main",
            ]
            origin = tmp_path / "trial-origin.git"
            assert git(origin, "rev-parse", BRANCH) == head
            assert git(origin, "rev-parse", "main") == initial
    finally:
        await conn.close()


async def draft_head(conn: asyncpg.Connection, root: Path) -> str:
    try:
        return await scalar_until(
            conn, "select head from delivery_events where kind='pull_request'", limit_s=65
        )
    except TimeoutError:
        events = await conn.fetch("select kind from ticket_activity order by id desc limit 8")
        runs = await conn.fetch("select stage, exit_code from runs order by started_at")
        checks = await conn.fetch("select verdict from check_runs")
        logs = [
            (path.name, path.read_text(errors="replace")[-500:])
            for path in (root / "state" / "hooks").glob("*.setup.log")
        ]
        pytest.fail(f"No draft. Events {events}, runs {runs}, checks {checks}, setup {logs}")

"""A new board process finishes a durable ticket check after its predecessor crashes."""

import asyncio
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import asyncpg
import httpx
from test_serve import COMMAND, free_port, wait_ready

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, git

# This fixture exercises an owner-queued check. Disable automatic shipping so only the
# HTTP request can enqueue it before the crash.
CHECK_CONFIG = "[checks]\ncommand = 'test -f work.txt'\n[agents]\nsandbox = false\nship = false\n"
ROWS = """select id, state, "commit", verdict from check_runs where subject = 'CF-1'"""


@contextmanager
def board(env: dict[str, str], port: int) -> Generator[subprocess.Popen[str]]:
    with (
        (Path(env["CODE_FACTORY_STATE_DIR"]).parent / f"board-{port}.log").open("a") as log,
        subprocess.Popen(  # noqa: S603  # project console script
            [COMMAND, "serve", "--no-open"],
            env=env,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=log,
        ) as process,
    ):
        try:
            assert wait_ready(port, process).status_code == 200
            yield process
        finally:
            process.kill()


async def queue_before_crash(env: dict[str, str], base: str) -> None:
    link = await asyncio.to_thread(
        subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
    )
    assert isinstance(link, str)
    async with httpx.AsyncClient(base_url=base, headers={"Origin": base}) as client:
        assert (await client.get(link.splitlines()[0])).status_code == 303
        response = await client.post("/api/tickets/trial/CF-1/checks")
        assert response.status_code == 201, response.text


async def test_restarted_board_finishes_the_original_queued_check(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    port = free_port()
    env = {
        **serve_env,
        "CODE_FACTORY_PORT": str(port),
        **{
            f"CODE_FACTORY_{key}_DIR": str(tmp_path / key.lower())
            for key in ("STATE", "RUN", "RELEASES")
        },
    }
    repo = tmp_path / "trial"
    repo.mkdir()
    git(repo, "init", "-qb", "main")
    commit(repo, "Initial", **{".code-factory/config.toml": CHECK_CONFIG})
    git(repo, "checkout", "-qb", "ticket/cf-1")
    head = commit(repo, "Build ticket", **{"work.txt": "Built\n"})
    git(repo, "checkout", "-q", "main")
    url = connection_url(settings).set(drivername="postgresql")
    conn = await asyncpg.connect(
        url.render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await conn.execute("insert into repositories(name,path) values('trial',$1)", str(repo))
        await conn.execute("""insert into tickets(repository,title,branch)
                              values('trial','Restart trial','ticket/cf-1')""")
        # Hold admission at the transaction boundary until the first process is dead.
        await conn.execute("""create function pause_claim() returns trigger language plpgsql as $$
            begin perform pg_advisory_xact_lock(hashtext(current_schema())); return new; end $$;
            create trigger pause_claim before update of started_at on check_runs
            for each row execute function pause_claim()""")
        await conn.execute("select pg_advisory_lock(hashtext(current_schema()))")
        with board(env, port):
            await queue_before_crash(env, f"http://127.0.0.1:{port}")
        await conn.execute("select pg_advisory_unlock(hashtext(current_schema()))")
        (original,) = await conn.fetch(ROWS)
        assert tuple(original)[1:] == ("queued", head, None)
        # Age only this fixture's lease to keep the normal test gate fast.
        await conn.execute(
            "update check_runs set beat_at = now() - interval '61 seconds' where id = $1",
            original["id"],
        )
        with board(env, port):
            async with asyncio.timeout(15):
                while True:
                    (recovered,) = await conn.fetch(ROWS)
                    if recovered["state"] in {"finished", "lost"}:
                        break
                    await asyncio.sleep(0.1)
            assert tuple(recovered) == (original["id"], "finished", head, "passed")
    finally:
        await conn.close()

"""A detached Build finishes across a real board process crash, using a local CLI fixture."""

import asyncio
import shlex
import subprocess
from pathlib import Path

import asyncpg
import httpx
import pytest
from test_queued_check_restart import CHECK_CONFIG, board
from test_serve import COMMAND, free_port

from code_factory.platform.config import Settings
from code_factory.platform.db.engine import connection_url
from git_support import commit, git, make_repo


def build_repo(tmp_path: Path) -> Path:
    repo = make_repo(tmp_path, "trial")
    commit(repo, "Configure checks", **{".code-factory/config.toml": CHECK_CONFIG})
    git(repo, "push", "origin", "main")
    return repo


def install_cli(tmp_path: Path, marker: Path, release: Path) -> None:
    cli = tmp_path / "claude"
    cli.write_text(
        "#!/bin/sh\nset -eu\n"
        f"echo started >> {shlex.quote(str(marker))}\n"
        f"while [ ! -f {shlex.quote(str(release))} ]; do sleep 0.1; done\n"
        "echo built > work.txt\ngit add work.txt\n"
        "git -c user.name=Builder -c user.email=builder@example.test commit -qm 'Finish build'\n"
    )
    cli.chmod(0o755)


async def assert_competing_start_refused(
    client: httpx.AsyncClient, path: str, original_id: str
) -> None:
    (resumed,) = (await client.get(path)).json()["runs"]
    assert resumed["id"] == original_id
    collision = await client.post(f"{path}/runs")
    assert collision.status_code == 409, collision.text
    assert (await client.get("/api/inbox")).json()["stopped"] == []


@pytest.mark.timeout(90)
async def test_active_build_survives_board_restart(
    serve_env: dict[str, str], tmp_path: Path, settings: Settings
) -> None:
    repo = build_repo(tmp_path)
    release = tmp_path / "release-build"
    marker = tmp_path / "started"
    install_cli(tmp_path, marker, release)
    port = free_port()
    env = {
        **serve_env,
        "PATH": f"{tmp_path}:{serve_env['PATH']}",
        "CODE_FACTORY_PORT": str(port),
        **{
            f"CODE_FACTORY_{key}_DIR": str(tmp_path / key.lower())
            for key in ("STATE", "RUN", "RELEASES")
        },
    }
    conn = await asyncpg.connect(
        connection_url(settings).set(drivername="postgresql").render_as_string(hide_password=False),
        server_settings={"search_path": env["CODE_FACTORY_DB_SCHEMA"]},
    )
    try:
        await conn.execute("insert into repositories(name,path) values('trial',$1)", str(repo))
        await conn.execute("""insert into tickets(repository,title,branch)
                              values('trial','Resume build','ticket/cf-1');
                              insert into stage_declarations(ticket_number,stage,at)
                              values(1,'build',now())""")
        base = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(base_url=base, headers={"Origin": base}) as client:
            path = "/api/tickets/trial/CF-1"
            with board(env, port):
                link = await asyncio.to_thread(
                    subprocess.check_output, [COMMAND, "sign-in"], env=env, text=True
                )
                assert isinstance(link, str)
                assert (await client.get(link.splitlines()[0])).status_code == 303
                start = await client.post(f"{path}/runs")
                if start.status_code == 409:
                    assert (await client.get(path)).json()["runs"], start.text
                else:
                    assert start.status_code == 201, start.text
                async with asyncio.timeout(20):
                    while not marker.exists():  # noqa: ASYNC110 -- separate OS process
                        await asyncio.sleep(0.1)
                (original,) = (await client.get(path)).json()["runs"]
                assert original["stage"] == "build"
            with board(env, port):
                await assert_competing_start_refused(client, path, original["id"])
                release.touch()
                page = {}
                try:
                    async with asyncio.timeout(30):
                        while True:
                            page = (await client.get(path)).json()
                            if page["check"] and page["check"].get("producer_run_ids"):
                                break
                            await asyncio.sleep(0.2)
                except TimeoutError:
                    run_log = tmp_path / "state" / "runs" / f"{original['id']}.log"
                    pytest.fail(
                        f"Build did not produce a check: {page.get('activity')!r}\n"
                        f"Build output: {run_log.read_text()}"
                    )
                assert page["check"]["producer_run_ids"] == [original["id"]]
                assert page["check"]["exit_code"] == 0
                assert page["check"]["commit"] == git(repo, "rev-parse", "ticket/cf-1")
                assert marker.read_text().splitlines() == ["started"]
    finally:
        release.touch()
        await conn.close()

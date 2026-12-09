"""Synthetic rows and live subprocesses for the manual two-Factory Docker regression."""

import asyncio
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import asyncpg
import httpx

from code_factory.runs.adapters.ps import Ps

RUN = "123456789abc"
STOP_CONTROL = "123456789abd"
PORT = 17811
STATE = Path("/data/state")
PIDS = STATE / "fixture-pids"


def start_process(args: list[str]) -> int:
    child = subprocess.Popen(  # noqa: S603 -- fixed Python fixture executables
        args, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    return child.pid


def start_run(run: str) -> int:
    log = STATE / "runs" / f"{run}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.touch()
    return start_process(
        [sys.executable, "-c", "import time; time.sleep(600)", str(log.with_suffix(".exit"))]
    )


async def insert_run(
    conn: asyncpg.Connection, run: str, ticket: int, pid: int, start: float
) -> None:
    await conn.execute(
        """insert into runs(factory_id,id,repository,ticket_key,ticket_id,stage,started_at,
           pid,pid_started_at,log,worktree) values('alice',$1,'trial',$2,$3,'read',now(),
           $4,to_timestamp($5),$6,'/tmp/alice/trial')""",
        run,
        f"CF-{ticket}",
        ticket,
        pid,
        start,
        str(STATE / "runs" / f"{run}.log"),
    )


async def seed(conn: asyncpg.Connection) -> None:
    await conn.execute("""
        insert into repositories(name,path) values('trial','/tmp/alice/trial');
        insert into tickets(repository,title)
        values('trial','Read the spec'),('trial','Stop control');
    """)
    pid = start_run(RUN)
    started = await Ps().start_time(pid)
    assert started is not None
    await insert_run(conn, RUN, 1, pid, started)
    preview = start_process(
        [
            sys.executable,
            "-c",
            (
                "from http.server import HTTPServer, SimpleHTTPRequestHandler; "
                "HTTPServer(('127.0.0.1',17811),SimpleHTTPRequestHandler).serve_forever()"
            ),
            f"CODE_FACTORY_PORT={PORT}",
        ]
    )
    started = await Ps().start_time(preview)
    assert started is not None
    await conn.execute(
        """
        insert into run_previews(factory_id,ticket_id,repository,pgid,
            pgid_started_at,port,started_at)
        values('alice',1,'trial',$1,to_timestamp($2),$3,now())""",
        preview,
        started,
        PORT,
    )
    await conn.execute(
        """
        insert into permission_requests(factory_id,id,run_id,repository,
            ticket_key,tool,summary,requested_at)
        values('alice','abcdef123456',$1,'trial','CF-1','Read','fixture',now())""",
        RUN,
    )
    await asyncio.to_thread(PIDS.write_text, f"{pid} {preview}")


def login() -> httpx.Client:
    base = "http://127.0.0.1:4000"
    command = str(Path(sys.executable).with_name("code-factory"))
    link = subprocess.check_output([command, "sign-in"], text=True).splitlines()[0]  # noqa: S603
    client = httpx.Client(base_url=base, headers={"Origin": base})
    assert client.get(link).status_code == 303
    return client


def browse() -> None:
    with closing(login()) as client:
        page = client.get("/api/tickets/trial/CF-1")
        page.raise_for_status()
        visible = RUN in {run["id"] for run in page.json()["runs"]}
        preview = client.get("/api/tickets/trial/CF-1/preview")
        preview.raise_for_status()
        sys.stdout.write(f"run visible={visible}, preview running={preview.json()['running']}\n")


def alive() -> None:
    for pid in PIDS.read_text().split():
        os.kill(int(pid), 0)
    httpx.get(f"http://127.0.0.1:{PORT}").raise_for_status()


async def main() -> None:
    command, *args = sys.argv[1:]
    conn = await asyncpg.connect(os.environ["CODE_FACTORY_DATABASE_URL"].replace("+asyncpg", ""))
    try:
        if command == "seed":
            await seed(conn)
        elif command == "snapshot":
            row = await conn.fetchrow(
                """select (select exit_code from runs where id=$1),
                (select status from permission_requests where id='abcdef123456'),
                exists(select 1 from run_previews where ticket_id=1)""",
                RUN,
            )
            sys.stdout.write(f"{tuple(row)}\n")
        elif command == "browse":
            await asyncio.to_thread(browse)
        elif command == "alive":
            await asyncio.to_thread(alive)
        elif command == "prepare-stop":
            pid = start_run(STOP_CONTROL)
            start = await Ps().start_time(pid)
            assert start is not None
            sys.stdout.write(f"{pid} {start}\n")
        elif command == "stop":
            # Publish the fixture immediately before the request, after login. This separates
            # the stop endpoint's decision from the background keeper's earlier collection.
            with closing(await asyncio.to_thread(login)) as client:
                await insert_run(conn, STOP_CONTROL, 2, int(args[0]), float(args[1]))
                response = await asyncio.to_thread(client.post, f"/api/runs/{STOP_CONTROL}/stop")
                response.raise_for_status()
                code = await conn.fetchval("select exit_code from runs where id=$1", STOP_CONTROL)
                sys.stdout.write(f"{code}\n")
        else:
            raise ValueError(command)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())

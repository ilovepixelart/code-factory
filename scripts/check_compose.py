"""Smoke-test the Compose setup with a disposable project and persisted volumes."""

import http.cookiejar
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.request import HTTPCookieProcessor, OpenerDirector, build_opener

ROOT = Path(__file__).resolve().parents[1]


def _run(env: dict[str, str], *argv: str) -> str:
    print(f"Running {' '.join(argv)}", file=sys.stderr, flush=True)
    result = subprocess.run(  # noqa: S603  # fixed Compose commands and an isolated project
        argv, cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True, check=True, timeout=300
    )
    return result.stdout


def _recover(env: dict[str, str], service: str, *command: str) -> None:
    """Interrupt one service and wait for its container to restart and become healthy."""
    container = _run(env, "docker", "compose", "ps", "-q", service).strip()
    status = (
        "docker",
        "inspect",
        "--format",
        "{{.RestartCount}} {{.State.Health.Status}}",
        container,
    )
    before = int(_run(env, *status).split()[0])
    _run(env, "docker", "compose", "exec", "-T", service, *command)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        count, health = _run(env, *status).split()
        if int(count) > before and health == "healthy":
            return
        time.sleep(1)
    msg = f"{service} did not restart automatically and become healthy within 60 seconds"
    raise RuntimeError(msg)


def _unattended_check(env: dict[str, str]) -> tuple[str, str]:
    """Change main with the HTTP client disconnected, then observe completion through Postgres."""
    execute = ("docker", "compose", "exec", "-T", "factory")
    commit = _run(
        env,
        *execute,
        "sh",
        "-ec",
        """
git init --quiet --initial-branch=main /repositories/offline-proof
cd /repositories/offline-proof
mkdir -p .code-factory
cat > .code-factory/config.toml <<'CONFIG'
[agents]
sandbox = false
[checks]
main = "test -f offline-marker"
CONFIG
touch offline-marker
git add .
git -c user.name=Fixture -c user.email=fixture@example.invalid commit --quiet -m fixture
git clone --bare --quiet . /repositories/offline-origin.git
git remote add origin /repositories/offline-origin.git
git fetch --quiet origin
git remote set-head origin main
git rev-parse HEAD
""",
    ).strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise RuntimeError("Fixture did not produce a Git commit")
    _run(env, *execute, "code-factory-container", "track", "/repositories/offline-proof")
    query = (
        "SELECT id, state, verdict FROM check_runs WHERE repository='offline-proof' "  # noqa: S608
        f"""AND subject='main' AND scope='full' AND "commit"='{commit}' ORDER BY id DESC LIMIT 1"""
    )
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        result = (
            _run(
                env,
                "docker",
                "compose",
                "exec",
                "-T",
                "db",
                "psql",
                "-U",
                "code_factory",
                "-d",
                "code_factory",
                "-Atc",
                query,
            )
            .strip()
            .split("|")
        )
        if result[1:2] == ["finished"]:
            if result[2] != "passed":
                raise RuntimeError(f"Unattended main check {result[0]} finished with {result[2]}")
            return commit, result[0]
        time.sleep(2)
    raise RuntimeError("No completed main check while the HTTP client was disconnected")


def _verify_reconnected_owner(env: dict[str, str], opener: OpenerDirector, base: str) -> None:
    commit, check_id = _unattended_check(env)
    with opener.open(
        base + f"/api/repositories/offline-proof/setup-checks/{check_id}", timeout=10
    ) as response:
        result = json.load(response)
    if result["commit"] != commit or result["verdict"] != "passed":
        raise RuntimeError("Reconnected owner did not see the passing check on the fixture commit")


def main() -> int:
    """Start and recreate the stack and check that the owner session survives."""
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        port = bound.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "COMPOSE_PROJECT_NAME": f"code-factory-smoke-{uuid.uuid4().hex[:12]}",
        "CODE_FACTORY_COMPOSE_PORT": str(port),
    }
    opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    try:
        began = time.monotonic()
        output = _run(env, "sh", "scripts/compose.sh")
        first_s = time.monotonic() - began
        link = re.search(rf"{re.escape(base)}/owner/[^\s]+", output)
        if link is None:
            msg = "the setup command did not print a sign-in link on the Compose port"
            raise RuntimeError(msg)
        with opener.open(link[0], timeout=10) as response:
            if b'<div id="app">' not in response.read():
                msg = "Compose did not serve the signed-in Vue application"
                raise RuntimeError(msg)
        execute = ("docker", "compose", "exec", "-T", "factory")
        _run(env, *execute, "git", "init", "--initial-branch=main", "/repositories/example")
        _run(env, *execute, "code-factory-container", "track", "/repositories/example")
        began = time.monotonic()
        _recover(
            env,
            "factory",
            "python",
            "-c",
            "import os, signal; from pathlib import Path; "
            "children = Path('/proc/1/task/1/children').read_text().split(); "
            "board, = [int(pid) for pid in children if b'serve' in "
            "Path(f'/proc/{pid}/cmdline').read_bytes().split(bytes(1))]; "
            "os.kill(board, signal.SIGKILL)",
        )
        crash_s = time.monotonic() - began
        with opener.open(base + "/api/repositories", timeout=10) as response:
            if b'"example"' not in response.read():
                msg = "the owner lost the tracked repository after a board crash"
                raise RuntimeError(msg)
        began = time.monotonic()
        _recover(
            env, "db", "gosu", "postgres", "sh", "-ec", 'pg_ctl -D "$PGDATA" stop -m immediate -W'
        )
        database_s = time.monotonic() - began
        with opener.open(base + "/api/repositories", timeout=10) as response:
            if b'"example"' not in response.read():
                msg = "the board lost the signed-in repository after PostgreSQL restarted"
                raise RuntimeError(msg)
        _run(env, "docker", "compose", "down")
        began = time.monotonic()
        _run(env, "sh", "scripts/compose.sh")
        restart_s = time.monotonic() - began
        with opener.open(base + "/api/repositories", timeout=10) as response:
            if b'"example"' not in response.read():
                msg = "Compose did not preserve the signed-in owner's repository after recreation"
                raise RuntimeError(msg)
        _verify_reconnected_owner(env, opener, base)
    finally:
        _run(env, "docker", "compose", "down", "--volumes")
    print(
        "Compose sign-in, persistence and unattended main check passed. "
        f"First start {first_s:.1f}s, crash recovery {crash_s:.1f}s, "
        f"database recovery {database_s:.1f}s, recreation {restart_s:.1f}s."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Verify the Local launcher, owner sign-in, repository tracking and harness discovery."""

import argparse
import http.cookiejar
import json
import os
import re
import signal
import subprocess
import tempfile
import time
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
SIGN_IN = re.compile(r"^sign in: (http://127\.0\.0\.1:\d+)/owner/(cfn_[\w-]+)$", re.MULTILINE)


def _verify(launcher: subprocess.Popen[bytes], log: Path, repo: Path) -> None:
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if launcher.poll() is not None:
            msg = f"Local launcher exited before sign-in (status {launcher.returncode})"
            raise RuntimeError(msg)
        match = SIGN_IN.search(log.read_text(errors="replace"))
        if match:
            break
        time.sleep(0.25)
    else:
        msg = "Local launcher did not print its owner sign-in within five minutes"
        raise TimeoutError(msg)
    base, nonce = match.groups()
    client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with client.open(f"{base}/owner/{nonce}", timeout=10) as response:
        if b'<div id="app">' not in response.read():
            msg = "Owner sign-in did not open the Vue application"
            raise RuntimeError(msg)
    with client.open(f"{base}/api/ready", timeout=10) as response:
        if json.load(response)["status"] != "ready":
            msg = "Database readiness failed"
            raise RuntimeError(msg)
    request = Request(  # noqa: S310  # loopback address from the local launcher
        f"{base}/api/repositories",
        data=json.dumps({"path": str(repo)}).encode(),
        headers={"Content-Type": "application/json", "Origin": base},
    )
    with client.open(request, timeout=20) as response:
        if response.status != HTTPStatus.CREATED or json.load(response)["name"] != repo.name:
            msg = "The signed-in owner could not track the local Git repository"
            raise RuntimeError(msg)
    with client.open(f"{base}/api/harnesses", timeout=20) as response:
        found = json.load(response)
        if any(not isinstance(found.get(key), bool) for key in ("claude", "codex")):
            msg = "Local harness discovery did not report Claude and Codex availability"
            raise RuntimeError(msg)


def main() -> None:
    """Use a dedicated Compose project or an explicitly supplied disposable database."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-test-database", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="factory-local-") as tmp:
        work = Path(tmp).resolve()
        repo = work / "example"
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)  # noqa: S603,S607
        env = {
            **os.environ,
            "CODE_FACTORY_STATE_DIR": str(work / "state"),
            "CODE_FACTORY_RUN_DIR": str(work / "run"),
            "CODE_FACTORY_RELEASES_DIR": str(work / "releases"),
            "CODE_FACTORY_NATIVE_PROJECT": work.name,
            "CODE_FACTORY_PORT": "0",
        }
        local = not args.existing_test_database
        if not local:
            address = urlsplit(env.get("CODE_FACTORY_DATABASE_URL", ""))
            if address.hostname not in {"127.0.0.1", "localhost"} or not address.path.endswith(
                "_test"
            ):
                parser.error("an explicit loopback database ending in _test is required")
        argv = ["sh", "scripts/start.sh", *(["--local"] if local else []), "--no-open"]
        log = work / "launcher.log"
        try:
            with (
                log.open("wb") as stream,
                subprocess.Popen(  # noqa: S603
                    argv,
                    cwd=ROOT,
                    env=env,
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                ) as launcher,
            ):
                try:
                    _verify(launcher, log, repo)
                finally:
                    if launcher.poll() is None:
                        os.killpg(launcher.pid, signal.SIGTERM)
        finally:
            if local:
                subprocess.run(  # noqa: S603
                    [  # noqa: S607
                        "docker",
                        "compose",
                        "-p",
                        work.name,
                        "-f",
                        "compose.yaml",
                        "-f",
                        "compose.native.yaml",
                        "down",
                        "--volumes",
                    ],
                    cwd=ROOT,
                    env=env,
                    check=True,
                )
    print("Local launcher, sign-in, readiness, Git tracking and harness discovery passed.")


if __name__ == "__main__":
    main()

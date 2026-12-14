"""An authenticated registry is only reachable from the trusted preparatory fetch."""

import base64
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anyio

from code_factory.agents.rules.srt import tree_settings
from code_factory.checks.adapters.seed import setup_command

NAME = "@example/widget"
PACKAGE = {"name": NAME, "version": "1.0.0", "main": "index.js"}
SOURCE = b"module.exports = 42;"
SEED = Path(__file__).resolve().parents[3] / "scripts" / "seed_pnpm.py"


def archive() -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as tar:
        for name, body in (("package.json", json.dumps(PACKAGE).encode()), ("index.js", SOURCE)):
            entry = tarfile.TarInfo("package/" + name)
            entry.size = len(body)
            tar.addfile(entry, io.BytesIO(body))
    return output.getvalue()


def fetch(root: Path, tree: Path, state: Path) -> None:
    token = secrets.token_hex(16)
    blob = archive()
    fetched = threading.Event()

    class Registry(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.headers.get("Authorization") != f"Bearer {token}":
                self.send_error(401)
                return
            if self.path.endswith(".tgz"):
                fetched.set()
                body = blob
            else:
                body = metadata
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Registry) as server:
        host = f"127.0.0.1:{server.server_port}"
        url = f"http://{host}/"
        dist = {
            "tarball": f"{url}{NAME}/-/widget-1.0.0.tgz",
            "integrity": "sha512-" + base64.b64encode(hashlib.sha512(blob).digest()).decode(),
        }
        metadata = json.dumps(
            {
                "name": NAME,
                "dist-tags": {"latest": "1.0.0"},
                "versions": {"1.0.0": {**PACKAGE, "dist": dist}},
            }
        ).encode()
        home = root / "home"
        home.mkdir()
        (home / ".npmrc").write_text(f"//{host}/:_authToken={token}\n")
        (tree / "package.json").write_text(json.dumps({"dependencies": {NAME: "1.0.0"}}))
        (tree / "pnpm-workspace.yaml").write_text(f"registries:\n  '@example': '{url}'\n")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for command in (
                ["pnpm", "install", "--lockfile-only", "--no-frozen-lockfile", "--ignore-scripts"],
                [sys.executable, str(SEED), "trial", str(tree), "--state-dir", str(state)],
            ):
                result = subprocess.run(  # noqa: S603
                    command,
                    cwd=tree,
                    env={"PATH": os.environ["PATH"], "HOME": str(home)},
                    timeout=45,
                    capture_output=True,
                    check=False,
                )
                assert token.encode() not in result.stdout + result.stderr
                assert result.returncode == 0, result.stderr
        finally:
            server.shutdown()
            worker.join()
        assert fetched.is_set()
        shutil.rmtree(home)
    for path in state.rglob("*"):
        if path.is_file():
            assert token.encode() not in path.read_bytes()


async def test_private_package_installs_offline_after_revoking_registry_access(
    tmp_path: Path,
) -> None:
    state, tree, scratch = tmp_path / "state", tmp_path / "trusted", tmp_path / "scratch"
    tree.mkdir()
    scratch.mkdir()
    await anyio.to_thread.run_sync(fetch, tmp_path, tree, state)
    for ticket in ("CF-1", "CF-2", ""):
        clone = tmp_path / f"clone {ticket or 'snapshot'}"
        shutil.copytree(tree, clone)
        rules = tree_settings(
            state=[str(state)],
            home=str(state),
            tree=str(clone),
            log=str(tmp_path / "log"),
            scratch=str(scratch),
            keys=[],
            hosts=[],
            denied=[],
        )
        config = tmp_path / "srt.json"
        config.write_text(rules)
        install = "pnpm install --offline --frozen-lockfile"
        async with setup_command(state, "trial", clone, install, ticket=ticket) as command:
            result = await anyio.run_process(
                ["srt", "--settings", str(config), "-c", command],
                env={
                    "PATH": os.environ["PATH"],
                    "HOME": os.environ["HOME"],
                    "CLAUDE_CODE_TMPDIR": str(scratch),
                    "XDG_RUNTIME_DIR": str(scratch),
                },
                cwd=clone,
                check=False,
            )
            assert result.returncode == 0, result.stderr
        assert (clone / "node_modules" / NAME / "index.js").read_bytes() == SOURCE
        assert not list(clone.glob(".factory-offline-*"))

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

NAME = "@example/widget"
PACKAGE = {"name": NAME, "version": "1.0.0", "main": "index.js"}
SOURCE = b"module.exports = 42;"
SEED = Path(__file__).resolve().parents[2] / "scripts" / "seed_pnpm.py"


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

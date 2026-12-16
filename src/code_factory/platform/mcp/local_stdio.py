"""Only run an explicitly selected installed Docker image by immutable id."""

import os
import re
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastmcp.client.transports import StdioTransport

from code_factory.platform.errors import BadRequestError, UnavailableError
from code_factory.platform.process import run_process
from code_factory.platform.programs import find_program


def image_id(url: str) -> str:
    """No shell, user-supplied flags, mutable tags or remote pulls."""
    if not re.fullmatch(r"docker://sha256:[a-f0-9]{64}", url):
        raise BadRequestError("Use docker://sha256: followed by the installed image's full ID.")
    return url.removeprefix("docker://")


@asynccontextmanager
async def local_server(url: str) -> AsyncGenerator[StdioTransport]:
    """Keep the stdio process unprivileged, networkless and separate from host files."""
    image = image_id(url)
    docker = await find_program("docker", [])
    if not docker:
        raise UnavailableError("Start Docker on the Factory host before using local MCP.")
    name = "factory-mcp-" + secrets.token_hex(16)
    args = [
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=32m",  # noqa: S108
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--memory=256m",
        "--cpus=1",
        "--pids-limit=64",
        "--log-driver=none",
        image,
    ]
    try:
        yield StdioTransport(
            command=str(docker), args=args, keep_alive=False, log_file=Path(os.devnull)
        )
    finally:
        # Closing stdio usually exits the server. Also reap a stalled container.
        await run_process([str(docker), "rm", "-f", name], timeout_s=8)

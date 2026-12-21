"""Managed main checkouts. Only unpublished, freshly reserved directories may be discarded."""

import os
import shutil
import stat
import tempfile
from pathlib import Path

import anyio
from pydantic import SecretStr

from code_factory.platform.errors import ConflictError, UnavailableError
from code_factory.platform.process import run_process
from code_factory.platform.programs import find_program
from code_factory.platform.text.git_auth import ManagedRemote
from code_factory.platform.text.git_host import HostedRepository

MAX_NAME_BYTES = 200


def _reserve(state: Path, name: str) -> Path:
    if state.resolve() != state:
        raise ConflictError("Managed storage cannot follow symbolic links.")
    parent = state / "projects"
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = parent.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or parent.resolve() != parent
    ):
        raise ConflictError(
            "Managed checkout storage must be a private, local directory without symlinks."
        )
    return Path(tempfile.mkdtemp(prefix="checkout-", dir=parent)) / name


async def clone(state: Path, remote: HostedRepository, key: SecretStr | None) -> Path:
    """Fetch an authenticated remote and check out HEAD without credentials."""
    name = remote.parts[-1]
    if name.startswith((".", "-")) or name.strip() != name or len(name.encode()) > MAX_NAME_BYTES:
        raise ConflictError("Unsupported repository name.")
    program = await find_program("git", [state])
    if not program:
        raise UnavailableError("Install Git in a trusted location.")
    root = await anyio.to_thread.run_sync(_reserve, state, name)
    env = {
        "PATH": "/usr/bin:/bin",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ALLOW_PROTOCOL": "https",
        "HOME": str(root.parent),
    }
    options = [
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "http.followRedirects=false",
        "-c",
        "credential.helper=",
    ]
    auth = ManagedRemote(remote, key).environment()
    try:
        for args, extra in [
            (
                [
                    "clone",
                    "--no-checkout",
                    "--no-recurse-submodules",
                    "--template=",
                    "--",
                    remote.web,
                    str(root),
                ],
                auth,
            ),
            (["-C", str(root), "checkout", "--quiet", "--no-recurse-submodules", "HEAD"], {}),
        ]:
            result = await run_process(
                [str(program), *options, *args], cwd=root.parent, env=env | extra, timeout_s=300
            )
            _require_success(result.code)
    except BaseException:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(shutil.rmtree, root.parent)
        raise
    return root


def _require_success(code: int | None) -> None:
    if code != 0:
        raise UnavailableError(
            "Clone failed. Check read access and the default branch, then retry."
        )

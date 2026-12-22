"""Start the agent, redact and copy its output, record its exit."""

import asyncio
import json
import os
import re
import signal
import sys
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path

from code_factory.runs.models import TIMEOUT_CODE
from code_factory.runs.rules.process import wrapper_status
from code_factory.runs.rules.stream import OutputRedaction

USAGE = "usage: runner <exit file> [--timeout-seconds <seconds>] -- <command> [args...]"
CONTEXT_VARIABLE = "CODE_FACTORY_OWNER_CONTEXT"
# The folder of the board's run files; the exit file is written there and nowhere else.
RUNS_VARIABLE = "CODE_FACTORY_RUNS_DIR"
NOT_FOUND = 127
CHUNK = 64 * 1024
TIMEOUT_NOTICE_SECONDS = 0.25
USAGE_STATUS = 2
# What the board names an exit file: a run id (`secrets.token_hex(6)`) and `.exit`.
_EXIT_NAME = re.compile(r"[0-9a-f]{12}\.exit")
_stop_requested = False


def _request_stop(_number: int, _frame: object) -> None:
    global _stop_requested  # noqa: PLW0603  # set by a signal handler, read once before the start
    _stop_requested = True


async def _say(text: str) -> None:
    await asyncio.to_thread(_write, text.encode() + b"\n")


def find_program(name: str, search: str) -> str | None:
    """`name` as a file this user may run in an absolute folder of `search`; a path is kept."""
    if "/" in name:
        return name if os.access(name, os.X_OK) else None
    for folder in search.split(os.pathsep):
        candidate = Path(folder) / name
        if Path(folder).is_absolute() and candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def load_redaction(reference: str | None, env: Mapping[str, str]) -> OutputRedaction:
    """Always protect run credentials, even when the run has no owner context file."""
    extra = (
        json.loads(Path(reference).read_text())["patterns"]
        if reference is not None and reference != ""
        else []
    )
    return OutputRedaction.for_run(env, extra)


def exit_file(text: str, runs: str | None) -> Path | None:
    """The exit file `text` names, or None unless it is a run's, by its absolute path in `runs`.

    Both are resolved first, so a link cannot lead the write out of the runs folder.
    """
    path = Path(text)
    if runs is None or runs == "" or not path.is_absolute() or ".." in path.parts:
        return None
    folder = os.path.realpath(runs)
    resolved = os.path.realpath(text)
    if not resolved.startswith(folder + os.sep) or Path(resolved).parent != Path(folder):
        return None
    return Path(resolved) if _EXIT_NAME.fullmatch(Path(resolved).name) else None


def record_exit(path: Path, code: int) -> None:
    """Write the exit code with an atomic rename, so a reader sees all of it or none."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.write_text(f"{code}\n")
    temporary.replace(path)


def _write(data: bytes) -> None:
    if data:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def _filter_and_write(stream: OutputRedaction, chunk: bytes) -> None:
    """Keep both matching and stdout backpressure off the supervisor's deadline clock."""
    _write(stream.push(chunk) if chunk else stream.finish())


async def _copy(reader: asyncio.StreamReader, stream: OutputRedaction) -> None:
    while True:
        chunk = await reader.read(CHUNK)
        await asyncio.to_thread(_filter_and_write, stream, chunk)
        if not chunk:
            return


async def run(exit_file: Path, command: Sequence[str], timeout_s: int | None = None) -> int:
    """Run `command`; the agent's exit code, recorded in `exit_file` first."""
    code = await _run(command, timeout_s)
    try:
        await asyncio.to_thread(record_exit, exit_file, code)
        if code == TIMEOUT_CODE:
            # A cancelled copy worker may still hold the stdout lock. The exit is already
            # recorded. Never let a stalled log delay group termination forever.
            with suppress(TimeoutError):
                async with asyncio.timeout(TIMEOUT_NOTICE_SECONDS):
                    await _say(f"the run exceeded its time limit of {timeout_s} seconds")
    finally:
        if code == TIMEOUT_CODE:
            # The wrapper owns this group. End descendants even when the board is offline.
            os.killpg(os.getpid(), signal.SIGKILL)
    return code


async def _run(command: Sequence[str], timeout_s: int | None) -> int:
    env = dict(os.environ)
    reference = env.pop(CONTEXT_VARIABLE, None)
    try:
        stream = await asyncio.to_thread(load_redaction, reference, env)
    except OSError, ValueError, KeyError, TypeError, RecursionError:
        await _say("the owner context to redact could not be read; the run did not start")
        return 1
    program = await asyncio.to_thread(find_program, command[0], env.get("PATH", ""))
    if program is None:
        await _say(f"{command[0]}: not found in the absolute folders of PATH")
        return NOT_FOUND
    if _stop_requested:
        return -signal.SIGTERM
    process = await asyncio.create_subprocess_exec(
        program,
        *command[1:],
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    assert process.stdout is not None  # noqa: S101  # PIPE was asked for
    try:
        async with asyncio.timeout(timeout_s):
            await asyncio.gather(_copy(process.stdout, stream), process.wait())
    except TimeoutError:
        return TIMEOUT_CODE
    except BaseException:
        # The wrapper is what supervises the agent: it never ends with the agent still running.
        if process.returncode is None:
            process.kill()
        await asyncio.shield(process.wait())
        raise
    return process.returncode if process.returncode is not None else 1


def main(argv: Sequence[str]) -> int:
    """The wrapper's exit status: the agent's, as `128 - code` for a signal death."""
    timeout_s = None
    if len(argv) >= 5 and argv[1] == "--timeout-seconds":  # noqa: PLR2004  # five required words
        try:
            timeout_s = int(argv[2])
        except ValueError:
            timeout_s = 0
        argv = [argv[0], *argv[3:]]
    if len(argv) < 3 or argv[1] != "--" or timeout_s == 0:  # noqa: PLR2004  # three required words
        sys.stderr.write(USAGE + "\n")
        return USAGE_STATUS
    if timeout_s is not None and (timeout_s < 0 or os.getpgrp() != os.getpid()):
        sys.stderr.write("a run deadline requires positive seconds and its own process group\n")
        return USAGE_STATUS
    # Taken out, so the agent the wrapper starts does not inherit it.
    recorded = exit_file(argv[0], os.environ.pop(RUNS_VARIABLE, None))
    if recorded is None:
        sys.stderr.write(
            "the exit file must be an absolute path to <12 hex digits>.exit in the folder "
            f"{RUNS_VARIABLE} names, not {argv[0]}\n"
        )
        return USAGE_STATUS
    signal.signal(signal.SIGTERM, _request_stop)  # a handler: an ignored signal survives exec
    return wrapper_status(asyncio.run(run(recorded, argv[2:], timeout_s)))

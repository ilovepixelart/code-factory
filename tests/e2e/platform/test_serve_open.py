"""`serve` opens the default browser signed in, only on a terminal and never when told not to."""

import os
import pty
import select
import socket
import subprocess
import sys
import threading
import time
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import override
from unittest.mock import ThreadingMock

import pytest
import uvicorn
from starlette.applications import Starlette

from code_factory.platform.cli import AnnouncingServer, Opener, wants_browser

LINK = "http://127.0.0.1:4999/owner/cfn_abc"
COMMAND = str(Path(sys.executable).parent / "code-factory")


@pytest.mark.parametrize(
    ("no_open", "setting", "terminal", "expected"),
    [
        (False, True, True, True),
        (True, True, True, False),
        (False, False, True, False),
        (False, True, False, False),
        (True, False, False, False),
    ],
)
def test_the_browser_is_wanted_only_on_a_terminal_and_when_not_switched_off(
    *, no_open: bool, setting: bool, terminal: bool, expected: bool
) -> None:
    assert wants_browser(no_open=no_open, setting=setting, is_terminal=terminal) is expected


class _StartupServer(AnnouncingServer):
    """Run Uvicorn's real startup and shutdown without waiting for a stop signal."""

    @override
    async def main_loop(self) -> None:
        return


def _serve_briefly(lines: list[str], opener: Opener | None) -> None:
    app = Starlette()
    app.state.startup_lines = lines
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(app, log_config=None)
        server = _StartupServer(config, "http://127.0.0.1", opener)
        server.run(sockets=[sock])
        assert server.started


def test_the_started_server_opens_the_sign_in_link_it_printed() -> None:
    opened = ThreadingMock(timeout=10)
    _serve_briefly([f"sign in: {LINK}"], opened)
    opened.wait_until_called()
    opened.assert_called_once_with(LINK)


def test_the_opener_runs_off_the_event_loop_thread() -> None:
    caller = ThreadingMock(timeout=10)
    _serve_briefly([f"sign in: {LINK}"], lambda _link: caller(threading.current_thread()))
    caller.wait_until_called()
    assert caller.call_args.args[0] is not threading.current_thread()


def test_serving_announcements_flush_in_order_off_the_event_loop() -> None:
    writers: list[threading.Thread] = []
    flushes: list[threading.Thread] = []

    class LauncherPipe(StringIO):
        @override
        def write(self, text: str, /) -> int:
            writers.append(threading.current_thread())
            return super().write(text)

        @override
        def flush(self) -> None:
            flushes.append(threading.current_thread())
            super().flush()

    with redirect_stdout(LauncherPipe()) as pipe:
        _serve_briefly(["first", "second"], None)
    assert pipe.getvalue() == "serving on http://127.0.0.1\nfirst\nsecond\n"
    assert writers
    assert flushes
    assert threading.current_thread() not in writers + flushes


def test_nothing_is_opened_without_an_opener_or_without_a_link() -> None:
    opened = ThreadingMock(timeout=10)
    _serve_briefly([f"sign in: {LINK}"], None)
    _serve_briefly(["something else"], opened)
    opened.assert_not_called()


def _browser_script(tmp_path: Path) -> tuple[Path, Path]:
    marker = tmp_path / "opened.txt"
    script = tmp_path / "browser.sh"
    script.write_text(f'#!/bin/sh\necho "$1" > "{marker}"\n')
    script.chmod(0o755)
    return script, marker


def _sign_in_link(fd: int) -> str:
    """Read complete lines from either the pipe or the terminal within one deadline."""
    deadline = time.monotonic() + 30
    output = bytearray()
    while True:
        remaining = max(0, deadline - time.monotonic())
        if not select.select([fd], [], [], remaining)[0]:
            pytest.fail("server did not announce a sign-in link")
        chunk = os.read(fd, 4096)
        assert chunk, "server closed stdout before announcing its sign-in link"
        output.extend(chunk)
        while b"\n" in output:
            line, _, output = output.partition(b"\n")
            if line.startswith(b"sign in: "):
                return line.removeprefix(b"sign in: ").strip().decode()


def _stop_serve(process: subprocess.Popen[str], master: int | None, slave: int | None) -> None:
    assert process.stdin is not None
    process.stdin.close()
    try:
        assert process.wait(timeout=20) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if process.stdout is not None:
            process.stdout.close()
        for fd in (master, slave):
            if fd is not None:
                os.close(fd)


def _run_serve(
    serve_env: dict[str, str],
    tmp_path: Path,
    *extra: str,
    terminal: bool,
    expect_open: bool = False,
    **env: str,
) -> str:
    """Start `serve` with a fake browser in `BROWSER`, wait for its sign-in line, stop it."""
    script, marker = _browser_script(tmp_path)
    full = {
        **serve_env,
        "BROWSER": f"{script} %s",
        "CODE_FACTORY_PORT": "0",
        "CODE_FACTORY_STOP_AT_EOF": "1",
        "CODE_FACTORY_OPEN": "true",  # a developer's own setting must not decide these tests
        **env,
    }
    master = slave = None
    if terminal:
        master, slave = pty.openpty()
    process = subprocess.Popen(  # noqa: S603  # our own console script, no shell
        [COMMAND, "serve", *extra],
        env=full,
        stdin=subprocess.PIPE,
        stdout=slave if slave is not None else subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        if master is None:
            assert process.stdout is not None
            return _sign_in_link(process.stdout.fileno())
        link = _sign_in_link(master)
        if expect_open:
            deadline = time.monotonic() + 10
            while not marker.exists() or not marker.stat().st_size:
                if time.monotonic() >= deadline:
                    pytest.fail("browser never received the sign-in link")
                time.sleep(0.02)
        return link
    finally:
        _stop_serve(process, master, slave)


def test_serve_on_a_terminal_opens_the_default_browser_with_the_link(
    serve_env: dict[str, str], tmp_path: Path
) -> None:
    link = _run_serve(serve_env, tmp_path, terminal=True, expect_open=True)
    opened = (tmp_path / "opened.txt").read_text().strip()
    assert opened == link
    assert opened.startswith("http://127.0.0.1:")
    assert "/owner/cfn_" in opened


def test_serve_with_stdout_not_a_terminal_opens_nothing(
    serve_env: dict[str, str], tmp_path: Path
) -> None:
    _run_serve(serve_env, tmp_path, terminal=False)
    assert not (tmp_path / "opened.txt").exists()


def test_serve_no_open_opens_nothing_even_on_a_terminal(
    serve_env: dict[str, str], tmp_path: Path
) -> None:
    _run_serve(serve_env, tmp_path, "--no-open", terminal=True)
    assert not (tmp_path / "opened.txt").exists()


def test_the_open_setting_false_opens_nothing_even_on_a_terminal(
    serve_env: dict[str, str], tmp_path: Path
) -> None:
    _run_serve(serve_env, tmp_path, terminal=True, CODE_FACTORY_OPEN="false")
    assert not (tmp_path / "opened.txt").exists()


def test_the_browser_test_launcher_never_opens_a_browser() -> None:
    launcher = (Path(__file__).resolve().parents[3] / "web/tests/e2e/fixtures.ts").read_text()
    assert "CODE_FACTORY_OPEN: 'false'" in launcher


def test_a_slow_opener_does_not_hold_the_server_back() -> None:
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def slow_browser(_link: str) -> None:
        entered.set()
        release.wait(timeout=10)
        finished.set()

    try:
        _serve_briefly([f"sign in: {LINK}"], slow_browser)
        assert entered.wait(timeout=10)
        assert not finished.is_set(), "server shutdown waited for the browser"
    finally:
        release.set()
        assert finished.wait(timeout=10)

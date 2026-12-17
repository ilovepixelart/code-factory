"""Resource use and content sensitivity of the local gate's checkout fingerprint."""

import importlib
import os
import shutil
import subprocess
import tracemalloc
from pathlib import Path

import pytest

from git_support import make_repo

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
MIB = 1024 * 1024


def test_fingerprint_streams_large_files_and_detects_a_same_size_tail_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    cache = importlib.import_module("gate_cache")
    monkeypatch.setattr(cache, "TOOLCHAIN", ())
    binary = repo / "asset.bin"
    with binary.open("wb") as stream:
        stream.truncate(32 * MIB)
    tracemalloc.start()
    try:
        original = cache.fingerprint("main")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(original) == 64
    assert peak < 4 * MIB
    with binary.open("r+b") as stream:
        stream.seek(-1, 2)
        stream.write(b"x")
    assert cache.fingerprint("main") != original


def test_fast_cache_is_scoped_and_force_always_runs(tmp_path: Path) -> None:
    """An unchanged successful local fast run is reusable. A full or forced pass is not."""

    root = tmp_path / "local"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(SCRIPTS / "gate.sh", scripts / "gate.sh")
    tools = root / "bin"
    tools.mkdir()
    for command, body in {
        "uv": """case "$*" in
  *"gate_delta.py base") echo base ;;
  *gate_delta.py*affected*) echo "python tests/unit/test_one.py" ;;
  *gate_cache.py*) echo valid ;;
  *pytest*) echo ran >> calls ;;
esac""",
        "gitleaks": "exit 0",
        "security": "exit 1",
    }.items():
        target = tools / command
        target.write_text("#!/bin/sh\n" + body + "\n")
        target.chmod(0o755)

    def fast(*args: str) -> str:
        return subprocess.run(  # noqa: S603
            ["/bin/sh", "scripts/gate.sh", "--fast", *args],
            cwd=root,
            env={"PATH": f"{tools}:{os.environ['PATH']}"},
            text=True,
            capture_output=True,
            timeout=15,
            check=True,
        ).stdout

    fast()
    assert "already passed (fast)" in fast()
    assert (root / "calls").read_text().splitlines() == ["ran"]
    assert not (root / ".pytest_cache/code-factory-gate-pass").exists()
    fast("--force")
    assert (root / "calls").read_text().splitlines() == ["ran", "ran"]


def test_migration_aliases_preserve_cache_sensitivity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    cache = importlib.import_module("gate_cache")
    monkeypatch.setattr(cache, "TOOLCHAIN", ())
    root = Path("src/code_factory/platform/db")
    (root / "alembic").mkdir(parents=True)
    (root / "alembic.ini").write_text("config")
    migration = root / "alembic/env.py"
    migration.write_text("before")
    for name in ("alembic", "alembic.ini"):
        Path(name).symlink_to(root / name)
    original = cache.fingerprint("main")
    assert len(original) == 64
    migration.write_text("after")
    assert cache.fingerprint("main") not in {"", original}
    Path("alembic.ini").unlink()
    Path("alembic.ini").symlink_to("../elsewhere")
    assert cache.fingerprint("main") == ""

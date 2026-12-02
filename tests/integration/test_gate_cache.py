"""Resource use and content sensitivity of the local gate's checkout fingerprint."""

import importlib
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

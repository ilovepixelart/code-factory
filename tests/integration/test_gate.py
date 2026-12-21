import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from coverage import CoverageData

from git_support import make_repo, write

GATE = Path(__file__).resolve().parents[2] / "scripts" / "gate.sh"


@pytest.mark.parametrize(
    "name",
    [
        "code_factory",
        "postgres",
        "x?host=evil_test",
        "a b_test",
        "Code_test",
        "code_factory/x_test",
    ],
)
def test_the_gate_refuses_a_test_database_name_that_is_not_plain(tmp_path: Path, name: str) -> None:
    _fake(tmp_path, "uv", 'touch "$HOME/uv-called"; exit 92')
    result = subprocess.run(  # noqa: S603  # the gate is this repository's own script
        ["/bin/sh", str(GATE)],
        env={
            "HOME": str(tmp_path),
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "TMPDIR": str(tmp_path),
            "CODE_FACTORY_TEST_DATABASE": name,
        },
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 1
    assert not (tmp_path / "uv-called").exists()
    assert result.stderr.strip() == (
        "gate: CODE_FACTORY_TEST_DATABASE must match [a-z0-9_]+_test (lowercase letters, "
        "digits and underscores, ending in _test)"
    )


def _fake(directory: Path, name: str, body: str) -> None:
    script = directory / name
    script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    script.chmod(0o755)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://localhost/code_factory",
        "postgresql+asyncpg://other.example/code_factory_test",
        "postgresql+asyncpg://localhost/code_factory_test?database=code_factory",
    ],
)
def test_the_gate_rejects_unsafe_runner_urls_before_checking_the_database(
    tmp_path: Path, url: str
) -> None:
    # Run the real URL guard, but never let gate preparation sync the caller's environment.
    _fake(
        tmp_path,
        "uv",
        f"""
case "$*" in
  "lock --check"|"sync --locked") exit 0 ;;
  "run --no-sync python scripts/gate_delta.py base"*) echo HEAD ;;
  "run --no-sync python -c "*) shift 3; exec "{sys.executable}" "$@" ;;
  *) exit 91 ;;
esac
""",
    )
    accessed = tmp_path / "keychain-accessed"
    _fake(tmp_path, "security", f"touch '{accessed}'; exit 1")
    result = subprocess.run(  # noqa: S603  # the gate and test URL are local fixture inputs
        ["/bin/sh", str(GATE), "--part", "backend-integration", "--base", "HEAD"],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "CODE_FACTORY_GATE_DATABASE_URL": url,
            "UV_NO_CACHE": "1",
        },
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 1
    assert "refusing to run tests" in result.stderr
    assert not accessed.exists()


@pytest.mark.parametrize("runner_url", ["", "postgresql+asyncpg://localhost/code_factory_test"])
def test_the_gate_does_not_hand_the_database_url_to_the_web_steps(
    tmp_path: Path, runner_url: str
) -> None:
    """The URL holds the password; the web steps (pnpm, vite, node) never need it."""
    seen = tmp_path / "seen"
    _fake(tmp_path, "security", "echo fake-password")
    _fake(tmp_path, "uv", f'echo "uv ${{CODE_FACTORY_DATABASE_URL:+set}}" >> {seen}')
    _fake(
        tmp_path,
        "pnpm",
        f'echo "pnpm ${{CODE_FACTORY_DATABASE_URL:+set}}'
        f'${{CODE_FACTORY_GATE_DATABASE_URL:+set}}" >> {seen}',
    )
    result = subprocess.run(  # noqa: S603  # the gate is this repository's own script
        ["/bin/sh", str(GATE)],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "CODE_FACTORY_TEST_DATABASE": "code_factory_gate_probe_test",
            "CODE_FACTORY_DATABASE_URL": "",
            "CODE_FACTORY_GATE_DATABASE_URL": runner_url,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = seen.read_text(encoding="utf-8").splitlines()
    assert "uv set" in lines
    pnpm_lines = [line for line in lines if line.startswith("pnpm")]
    assert pnpm_lines
    assert set(pnpm_lines) == {"pnpm "}


@pytest.mark.parametrize(
    ("selected", "pytest_args"),
    [
        ("", None),
        ("vue", None),
        ("components", None),
        ("python tests/unit/test_example.py", "pytest --no-cov tests/unit/test_example.py"),
        ("python tests/runs/test_example.py", "pytest --no-cov tests/runs/test_example.py"),
        ("python tests/runs", "pytest --no-cov -n 3 --dist worksteal tests/runs"),
    ],
)
def test_fast_gate_only_prepares_the_database_for_selected_python_tests(
    tmp_path: Path, selected: str, pytest_args: str | None
) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    gate = scripts / GATE.name
    gate.write_bytes(GATE.read_bytes())
    tools = tmp_path / "bin"
    tools.mkdir()
    seen = tmp_path / "seen"
    _fake(tools, "security", f'echo "database" >> "{seen}"\necho fake-password')
    _fake(tools, "pnpm", f'echo "pnpm $*" >> "{seen}"')
    _fake(tools, "gitleaks", "exit 0")
    _fake(
        tools,
        "uv",
        f"""
printf '%s\\n' "$*" >> "{seen}"
case "$*" in
  *"gate_delta.py base") echo base ;;
  *"gate_delta.py affected"*) printf '%s\\n' "{selected}" ;;
esac
""",
    )
    result = subprocess.run(  # noqa: S603  # the gate and its fake commands are local fixtures
        ["/bin/sh", str(gate), "--fast", "--secrets"],
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "CODE_FACTORY_GATE_DATABASE_URL": "",
            "CODE_FACTORY_TEST_DATABASE": "code_factory_gate_probe_test",
            "CODE_FACTORY_FAST_TEST_WORKERS": "3",
        },
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = seen.read_text(encoding="utf-8").splitlines()
    assert "run --no-sync python scripts/gate_scan.py gitleaks base" in lines
    assert ("database" in lines) == (pytest_args is not None and "tests/unit/" not in selected)
    if pytest_args is not None:
        assert f"run --no-sync {pytest_args}" in lines
    if selected == "components":
        assert any("exec vitest run --project component --changed base" in line for line in lines)
    if selected == "vue":
        assert any("exec vitest run --project unit" in line for line in lines)


def _run_part(
    tmp_path: Path, *args: str, scan_code: int = 0, test_code: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    gate = scripts / GATE.name
    gate.write_bytes(GATE.read_bytes())
    tools = tmp_path / "bin"
    tools.mkdir()
    seen = tmp_path / "seen"
    seen.touch()
    _fake(tools, "security", f'echo "database" >> "{seen}"\necho fake-password')
    _fake(tools, "pnpm", f'echo "pnpm $*" >> "{seen}"')
    _fake(tools, "gitleaks", "exit 0")
    _fake(
        tools,
        "uv",
        f"""
printf '%s\\n' "$*" >> "{seen}"
case "$*" in
  *"gate_delta.py base") echo base ;;
  "run --no-sync python -c "*) shift 3; exec "{sys.executable}" "$@" ;;
  *"gate_shard.py tests/integration 2/3")
    echo tests/integration/a/test_x.py
    echo tests/integration/test_y.py
    ;;
  *"gate_scan.py semgrep"*|*"gate_mutation.py"*) exit {scan_code} ;;
  *"pytest -n"*) exit {test_code} ;;
esac
""",
    )
    result = subprocess.run(  # noqa: S603  # the gate and its fake commands are local fixtures
        ["/bin/sh", str(gate), "--force", *args],
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "CODE_FACTORY_GATE_DATABASE_URL": "",
            "CODE_FACTORY_TEST_DATABASE": "code_factory_gate_probe_test",
            "CODE_FACTORY_TEST_WORKERS": "3",
        },
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    return result, seen.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    ("part", "runs", "database"),
    [
        ("static", "run --no-sync lint-imports", False),
        (
            "backend-unit",
            "run --no-sync pytest -n 3 --dist worksteal --cov-fail-under=0 tests/unit",
            False,
        ),
        (
            "backend-integration",
            "run --no-sync pytest -n 3 --dist worksteal --cov-fail-under=0 tests/integration",
            True,
        ),
        (
            "backend-e2e",
            "run --no-sync pytest -n 3 --dist worksteal --cov-fail-under=0 tests/e2e",
            True,
        ),
        ("web", "pnpm --dir web build", False),
        ("web-static", "pnpm --dir web lint", False),
        ("web-tests", "pnpm --dir web build", False),
    ],
)
def test_a_gate_part_runs_its_own_suite_and_nothing_of_the_others(
    tmp_path: Path, part: str, runs: str, *, database: bool
) -> None:
    result, lines = _run_part(tmp_path, "--secrets", "--part", part)

    assert result.returncode == 0, result.stderr
    assert runs in lines
    assert ("database" in lines) == database
    assert any("pytest" in line for line in lines) == part.startswith("backend-")
    assert any(line.startswith("pnpm") for line in lines) == part.startswith("web")
    if part.startswith("web"):
        assert ("pnpm --dir web typecheck" in lines) == (part != "web-tests")
        assert any("pnpm --dir web run test" in line for line in lines) == (part != "web-static")
        assert ("pnpm --dir web build" in lines) == (part != "web-static")
    branch_checks = {
        "run --no-sync python scripts/gate_delta.py review --base base",
        "run --no-sync python scripts/gate_scan.py gitleaks base",
    }
    assert branch_checks <= set(lines) if part == "static" else not branch_checks & set(lines)


def test_an_unknown_gate_part_is_refused_with_the_parts_named(tmp_path: Path) -> None:
    result, lines = _run_part(tmp_path, "--part", "everything")

    assert (result.returncode, result.stderr.strip()) == (
        2,
        (
            "gate: --part takes static, backend-unit, backend-integration, backend-e2e, "
            "web, web-static or web-tests"
        ),
    )
    assert lines == []


def test_a_sharded_part_runs_only_the_files_of_its_shard(tmp_path: Path) -> None:
    result, lines = _run_part(tmp_path, "--part", "backend-integration", "--shard", "2/3")

    assert result.returncode == 0, result.stderr
    assert "run --no-sync python scripts/gate_shard.py tests/integration 2/3" in lines
    assert (
        "run --no-sync pytest -n 3 --dist worksteal --cov-fail-under=0 "
        "tests/integration/a/test_x.py tests/integration/test_y.py"
    ) in lines
    assert not any(line.endswith("--cov-fail-under=0 tests/integration") for line in lines)


def test_merge_advisories_report_tool_errors_without_failing_the_gate(tmp_path: Path) -> None:
    result, lines = _run_part(tmp_path, "--semgrep", "rules.yml", "--mutation", scan_code=7)

    assert result.returncode == 0, result.stderr
    assert "gate: warning: semgrep exited 7" in result.stdout
    assert "gate: warning: mutation exited 7" in result.stdout
    assert "run --no-sync python scripts/gate_scan.py semgrep base --config rules.yml" in lines
    assert "run --no-sync python scripts/gate_mutation.py base" in lines


def test_merge_advisories_leave_required_tests_blocking(tmp_path: Path) -> None:
    result, lines = _run_part(tmp_path, "--semgrep", "rules.yml", "--mutation", test_code=1)

    assert result.returncode == 1, result.stderr
    assert "gate: pytest FAILED (exit 1)" in result.stderr
    assert not any("gate_mutation.py" in line for line in lines)


def test_semgrep_reports_findings_for_changed_files_without_failing(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    rules = tmp_path / "rules.yml"
    rules.write_text("rules: []\n", encoding="utf-8")
    write(repo, "changed.py", "VALUE = True\n")
    seen = tmp_path / "scan-arguments"
    _fake(tmp_path, "semgrep", f"printf '%s\\n' \"$@\" > '{seen}'\nexit 1")
    scanner = GATE.with_name("gate_scan.py")

    result = subprocess.run(  # noqa: S603  # the checked-in scanner wrapper over fixture inputs
        [sys.executable, str(scanner), "semgrep", "HEAD", "--config", str(rules)],
        cwd=repo,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )

    assert result.returncode == 0, result.stderr
    assert "Semgrep warning" in result.stdout
    args = seen.read_text(encoding="utf-8").splitlines()
    assert "--error" in args
    assert args[args.index("--") + 1 :] == ["changed.py"]


def test_empty_shard_finishes_without_starting_pytest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = tmp_path / ".coverage.shard"
    monkeypatch.setenv("COVERAGE_FILE", str(artifact))
    result, lines = _run_part(tmp_path, "--part", "backend-unit", "--shard", "1/1000", test_code=1)
    assert result.returncode == 0
    assert "no test files assigned" in result.stdout
    assert not any("pytest -n" in line for line in lines)
    assert artifact.is_file()
    data = CoverageData(basename=str(artifact))
    data.read()
    assert data.has_arcs()
    assert not data.measured_files()


def test_the_gate_checks_the_default_schema_whatever_a_local_settings_file_names(
    tmp_path: Path,
) -> None:
    """A `.env.local` naming a schema of the board's own database must not redirect the check.

    The gate chooses the database, so it chooses the schema too: the process environment wins
    over a settings file. The test runs choose their own schemas, so they are handed none.
    """
    seen = tmp_path / "seen"
    _fake(tmp_path, "security", "echo fake-password")
    _fake(tmp_path, "uv", f'echo "$* schema=${{CODE_FACTORY_DB_SCHEMA:-}}" >> {seen}')
    _fake(tmp_path, "pnpm", "exit 0")
    environment = {k: v for k, v in os.environ.items() if k != "CODE_FACTORY_DB_SCHEMA"}
    result = subprocess.run(  # noqa: S603  # the gate is this repository's own script
        ["/bin/sh", str(GATE)],
        env={
            **environment,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "CODE_FACTORY_TEST_DATABASE": "code_factory_gate_probe_test",
            "CODE_FACTORY_DATABASE_URL": "",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = seen.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if "code-factory db " in line] == [
        "run --no-sync --quiet code-factory db check schema=public"
    ]
    assert {line.rsplit(" ", 1)[1] for line in lines if "code-factory db " not in line} == {
        "schema="
    }


@pytest.mark.parametrize("failure", [False, True])
def test_gate_sync_uses_a_private_environment_even_when_nested(
    tmp_path: Path, *, failure: bool
) -> None:
    """An inherited target, local .venv symlink and active interpreter are all off limits."""
    root = tmp_path / "checkout"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    gate = scripts / "gate.sh"
    gate.write_bytes(GATE.read_bytes())
    shared = tmp_path / "shared"
    shared.mkdir()
    (root / ".venv").symlink_to(shared, target_is_directory=True)
    sentinel = shared / "partial.log"
    sentinel.write_bytes(b"unique checkpoint")
    before = sentinel.stat().st_mtime_ns
    scratch = tmp_path / "gate scratch"
    scratch.mkdir()
    seen = tmp_path / "targets"
    _fake(
        tmp_path,
        "uv",
        """
set -eu
test -z "${VIRTUAL_ENV:-}${UV_ACTIVE:-}${CONDA_PREFIX:-}" || exit 92
case "$UV_PROJECT_ENVIRONMENT" in
  "$TMPDIR"/code-factory-gate.*/venv) ;;
  *) exit 93 ;;
esac
if [ "$1" = sync ]; then
  mkdir "$UV_PROJECT_ENVIRONMENT" || exit 94
  echo "$UV_PROJECT_ENVIRONMENT" >> "$SEEN"
  exit "$SYNC_STATUS"
fi
case "$*" in
  *"gate_delta.py base"*) echo HEAD ;;
  *"gate_delta.py affected"*) echo none ;;
esac
""",
    )
    _fake(tmp_path, "gitleaks", "exit 0")
    _fake(tmp_path, "git", "exit 1")
    unrelated = scratch / "unrelated"
    unrelated.touch()
    for inherited in (str(shared), "../shared", ""):
        result = subprocess.run(  # noqa: S603  # copied gate and fixture tools only
            ["/bin/sh", str(gate), "--fast", "--force"],
            env={
                "HOME": str(tmp_path),
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "TMPDIR": str(scratch.resolve()),
                "UV_PROJECT_ENVIRONMENT": inherited,
                "VIRTUAL_ENV": str(shared),
                "CONDA_PREFIX": str(shared),
                "UV_ACTIVE": "1",
                "SEEN": str(seen),
                "SYNC_STATUS": "42" if failure else "0",
            },
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == (42 if failure else 0), result.stderr
    targets = seen.read_text().splitlines()
    assert len(set(targets)) == 3
    assert list(scratch.iterdir()) == [unrelated]
    assert list(shared.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"unique checkpoint"
    assert sentinel.stat().st_mtime_ns == before
    assert (root / ".venv").resolve() == shared.resolve()


def test_gate_requires_a_private_directory_before_uv(tmp_path: Path) -> None:
    gate = tmp_path / "scripts" / "gate.sh"
    gate.parent.mkdir()
    gate.write_bytes(GATE.read_bytes())
    marker = tmp_path / "uv-called"
    _fake(tmp_path, "uv", 'touch "$HOME/uv-called"; exit 1')
    _fake(tmp_path, "mktemp", "exit 1")
    result = subprocess.run(  # noqa: S603  # copied gate with fixture tools
        ["/bin/sh", str(gate), "--fast", "--force"],
        env={"HOME": str(tmp_path), "PATH": f"{tmp_path}:/usr/bin:/bin", "TMPDIR": str(tmp_path)},
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert not marker.exists()


@pytest.mark.parametrize(
    "target", ["UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "CONDA_PREFIX", "local", "cfg", "physical"]
)
def test_gate_rejects_scratch_inside_an_environment(tmp_path: Path, target: str) -> None:
    root = tmp_path / "checkout"
    gate = root / "scripts" / "gate.sh"
    gate.parent.mkdir(parents=True)
    gate.write_bytes(GATE.read_bytes())
    shared = tmp_path / "shared"
    scratch = shared / "nested" / "scratch"
    scratch.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(scratch, target_is_directory=True)
    env = {"HOME": str(tmp_path), "PATH": f"{tmp_path}:/usr/bin:/bin", "TMPDIR": str(alias)}
    if target == "physical":
        # link/.. must mean the physical parent for the gate and all its tools.
        (tmp_path / "link").symlink_to(shared / "nested", target_is_directory=True)
        (tmp_path / "other").mkdir()
        (shared / "other").mkdir()
        env["TMPDIR"] = str(tmp_path / "link" / ".." / "other")
        (shared / "conda-meta").mkdir()
    elif target == "local":
        (root / ".venv").symlink_to(shared, target_is_directory=True)
    elif target == "cfg":
        (shared / "pyvenv.cfg").touch()
    else:
        env[target] = "../shared"
    _fake(tmp_path, "uv", 'touch "$HOME/uv-called"; exit 1')
    _fake(tmp_path, "mktemp", 'touch "$HOME/mktemp-called"; exit 1')
    result = subprocess.run(  # noqa: S603  # fixture gate and fakes
        ["/bin/sh", str(gate), "--fast", "--force"],
        env=env,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert not (tmp_path / "mktemp-called").exists()
    assert not (tmp_path / "uv-called").exists()


def test_concurrent_gate_lock_failures_clean_only_their_own_scratch(tmp_path: Path) -> None:
    gate = tmp_path / "scripts" / "gate.sh"
    gate.parent.mkdir()
    gate.write_bytes(GATE.read_bytes())
    shared = tmp_path / "shared"
    shared.mkdir()
    sentinel = shared / "log"
    sentinel.write_bytes(b"preserved")
    before = sentinel.stat().st_mtime_ns
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(scratch, target_is_directory=True)
    _fake(
        tmp_path,
        "uv",
        """
set -eu
[ "$1" = lock ] || exit 99
mkdir "$UV_PROJECT_ENVIRONMENT"
touch "$UV_PROJECT_ENVIRONMENT/partial"
ln -s "$HOME/shared" "$UV_PROJECT_ENVIRONMENT/outside"
echo "$UV_PROJECT_ENVIRONMENT" > "$HOME/$SELF"
i=0
while [ ! -s "$HOME/$OTHER" ]; do
  i=$((i+1))
  [ "$i" -lt 100 ] || exit 98
  sleep 0.05
done
exit 42
""",
    )
    children = [
        subprocess.Popen(  # noqa: S603  # local fixture, fake lock only
            ["/bin/sh", str(gate), "--fast", "--force"],
            env={
                "HOME": str(tmp_path),
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "TMPDIR": str(alias),
                "SELF": name,
                "OTHER": peer,
            },
        )
        for name, peer in (("first", "second"), ("second", "first"))
    ]
    try:
        assert [child.wait(timeout=10) for child in children] == [42, 42]
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    paths = {Path((tmp_path / name).read_text().strip()) for name in ("first", "second")}
    assert len(paths) == 2
    assert all(path.parent.parent == scratch.resolve() for path in paths)
    assert list(scratch.iterdir()) == []
    assert sentinel.read_bytes() == b"preserved"
    assert sentinel.stat().st_mtime_ns == before


@pytest.mark.parametrize("phase", ["lock", "sync"])
def test_interrupted_preparation_reaps_the_child_before_cleanup(
    tmp_path: Path, phase: str, capfd: pytest.CaptureFixture[str]
) -> None:
    gate = tmp_path / "scripts" / "gate.sh"
    gate.parent.mkdir()
    gate.write_bytes(GATE.read_bytes())
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    _fake(
        tmp_path,
        "uv",
        """
[ "$1" = "$PHASE" ] || exit 0
mkdir "$UV_PROJECT_ENVIRONMENT"
trap 'test -d "$UV_PROJECT_ENVIRONMENT" && touch "$HOME/alive"; wait "$worker"; exit 1' TERM
(
  trap 'test -d "$UV_PROJECT_ENVIRONMENT" && touch "$HOME/worker-stopped"; exit 0' TERM
  echo "$$" > "$HOME/ready"
  sleep 8
) &
worker=$!
wait "$worker"
""",
    )
    ready = tmp_path / "ready"
    with subprocess.Popen(  # noqa: S603  # isolated fake tool
        ["/bin/sh", str(gate), "--fast", "--force"],
        env={
            "HOME": str(tmp_path),
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "TMPDIR": str(scratch),
            "PHASE": phase,
        },
        start_new_session=True,
    ) as child:
        try:
            deadline = time.monotonic() + 5
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert ready.exists()
            child.terminate()
            assert child.wait(timeout=6) == 130
        finally:
            if child.poll() is None:
                os.killpg(child.pid, 9)
    assert (tmp_path / "alive").exists()
    assert (tmp_path / "worker-stopped").exists()
    retained = list(scratch.iterdir())
    if retained:
        assert len(retained) == 1
        assert f"retained {retained[0]}" in capfd.readouterr().err
        assert (retained[0] / "venv").is_dir()


def test_full_gate_shutdown_is_bounded_without_a_terminal(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    gate = tmp_path / "scripts" / "gate.sh"
    gate.parent.mkdir()
    # Keep the real signal escalation but shorten its two grace periods.
    gate.write_text(
        GATE.read_text()
        .replace("GRACE_SECONDS=30", "GRACE_SECONDS=1")
        .replace("allow_shutdown 5", "allow_shutdown 1")
    )
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    _fake(tmp_path, "security", "echo fixture")
    _fake(tmp_path, "git", "exit 1")
    _fake(tmp_path, "pnpm", "exit 0")
    _fake(
        tmp_path,
        "uv",
        """
case "$*" in
  *"pytest -n"*)
    trap '' INT TERM
    echo "$$" > "$HOME/running"
    for n in 1 2 3 4 5 6 7 8; do sleep 1; done
    touch "$HOME/survived"
    ;;
esac
exit 0
""",
    )
    with subprocess.Popen(  # noqa: S603  # fixture only, no actual database or package manager
        ["/bin/sh", str(gate), "--force"],
        env={"HOME": str(tmp_path), "PATH": f"{tmp_path}:/usr/bin:/bin", "TMPDIR": str(scratch)},
        start_new_session=True,
    ) as child:
        try:
            deadline = time.monotonic() + 5
            while not (tmp_path / "running").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert (tmp_path / "running").exists()
            child.terminate()
            assert child.wait(timeout=6) == 130
            if list(scratch.iterdir()):
                assert "retained" in capfd.readouterr().err
            assert not (tmp_path / "survived").exists()
            worker = int((tmp_path / "running").read_text())
            with pytest.raises(ProcessLookupError):
                os.kill(worker, 0)
        finally:
            if child.poll() is None:
                os.killpg(child.pid, 9)

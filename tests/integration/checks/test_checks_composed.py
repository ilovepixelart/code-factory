"""A ticket check of the composed app: the real srt, with the settings the app builds."""

import asyncio
import json
import shlex
import shutil
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app_lifespan import IDLE_MODULES
from checks_support import script, write_config
from code_factory.app import build_services
from code_factory.checks.models import Verdict
from code_factory.checks.service import CheckService
from code_factory.git.service import GitService
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine
from code_factory.platform.errors import ConflictError
from code_factory.platform.module import Resources
from code_factory.tickets.models import NewTicket, Ticket
from code_factory.tickets.service import ActivityService, TicketService
from git_support import commit, git


@pytest.fixture
def composed(settings: Settings, uow: UnitOfWork, state: Path) -> CheckService:
    """The check service as `app.py` wires it, its state in the test's folder."""
    own = settings.model_copy(update={"state_dir": state})
    resources = Resources(own, create_engine(own), uow, BackgroundTasks())
    return build_services(resources, IDLE_MODULES).get(CheckService)


async def test_a_ticket_check_runs_inside_srt_and_records_its_verdict(
    composed: CheckService,
    activity: ActivityService,
    started: Ticket,
    tracked: Path,
) -> None:
    command = 'echo inside > "$CLAUDE_CODE_TMPDIR/made" && cat "$CLAUDE_CODE_TMPDIR/made"'
    write_config(tracked, f"[checks]\ncommand = '{command}'\n")
    row = await composed.run_now(await composed.start(started.id))

    assert row.verdict is Verdict.PASSED, Path(row.log_path).read_text()
    page = await activity.list_activity(started.id, kinds=["checks"], limit=10)
    [record] = [item.data for item in page.items]
    assert record["exit_code"] == 0
    assert Path(record["log"]).read_text().splitlines()[0] == "inside"


async def test_a_prebuild_proof_seals_an_expected_failure_inside_srt(
    composed: CheckService,
    started: Ticket,
    tracked: Path,
    state: Path,
    tmp_path: Path,
    settings: Settings,
    uow: UnitOfWork,
) -> None:
    path = "tests/test_contract.py"
    expected = "the contract is missing"
    git(tracked, "switch", started.branch)
    head = commit(
        tracked,
        "Define the contract",
        **{path: f"def test_contract():\n    assert False, {expected!r}\n"},
    )
    git(tracked, "switch", "main")
    write_config(tracked, "[checks]\ncommand = 'true'\n")
    owner = tmp_path / "owner"
    owner.mkdir()
    scripts = Path(__file__).resolve().parents[3] / "scripts"
    for name in ("gate_spec_lock.py", "gate_delta.py"):
        shutil.copyfile(scripts / name, owner / name)
    command = shlex.join([sys.executable, str(owner / "gate_spec_lock.py"), "prove"])
    verifier = script(owner / "verify", f'exec {command} "$@"')
    requests = state / "spec-lock-requests"
    requests.mkdir(parents=True)
    name = f"{started.id}.json"
    request = {"argv": [str(verifier), "--check", f"{path}::test_contract", expected]}
    (requests / name).write_text(json.dumps(request), encoding="utf-8")

    assert await composed.prepare_build(started.id)
    await composed.verify_build(started.id, head)

    receipt = json.loads((state / "spec-locks" / name).read_text())
    assert receipt["commit"] == head
    assert set(receipt["files"]) == {path}

    peer_state = tmp_path / "peer-board"
    own = settings.model_copy(update={"state_dir": peer_state})
    resources = Resources(own, create_engine(own), uow, BackgroundTasks())
    peer = build_services(resources, IDLE_MODULES).get(CheckService)
    with pytest.raises(ConflictError, match=r"request .*missing"):
        await peer.prepare_build(started.id)
    shutil.copytree(requests, peer_state / "spec-lock-requests")
    with pytest.raises(ConflictError, match=r"receipt .*missing"):
        await peer.verify_build(started.id, head)
    shutil.copytree(state / "spec-locks", peer_state / "spec-locks")
    assert not await peer.prepare_build(started.id)
    await peer.verify_build(started.id, head)


async def test_a_ticket_check_cannot_write_outside_its_tree(
    composed: CheckService, started: Ticket, tracked: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.txt"
    write_config(tracked, f"[checks]\ncommand = 'echo escaped > {outside}'\n")
    row = await composed.run_now(await composed.start(started.id))

    log = Path(row.log_path).read_text()
    assert (row.verdict, row.exit_code) == (Verdict.FAILED, 1), log
    assert not outside.exists()
    assert "Operation not permitted" in log or "Read-only file system" in log


# A test run writes caches into its tree (Python's __pycache__, a build folder); those files are
# not the commit's, so they must not cost the commit its verdict.
async def test_a_check_that_leaves_a_new_untracked_file_keeps_its_verdict(
    composed: CheckService, started: Ticket, tracked: Path
) -> None:
    write_config(
        tracked, "[checks]\ncommand = 'mkdir -p __pycache__ && echo x > __pycache__/c.pyc'\n"
    )
    row = await composed.run_now(await composed.start(started.id))

    assert row.verdict is Verdict.PASSED, Path(row.log_path).read_text()


async def test_a_check_that_changes_a_tracked_file_gives_no_verdict(
    composed: CheckService, started: Ticket, tracked: Path
) -> None:
    write_config(tracked, "[checks]\ncommand = 'echo changed >> readme.md'\n")
    row = await composed.run_now(await composed.start(started.id))

    assert row.verdict is not Verdict.PASSED
    assert row.exit_code == -1


async def test_agent_worktree_setup_runs_contained_before_it_is_reused(
    settings: Settings, uow: UnitOfWork, state: Path, started: Ticket, tracked: Path, tmp_path: Path
) -> None:
    own = settings.model_copy(update={"state_dir": state})
    resources = Resources(own, create_engine(own), uow, BackgroundTasks())
    git_service = build_services(resources, IDLE_MODULES).get(GitService)
    plain = await git_service.start_worktree(started.repository, started.id, attempt=1)
    assert plain.made
    assert not (state / "hooks" / f"{plain.name}.setup.log").exists()
    outside = tmp_path / "outside.txt"
    command = (
        'test -d "$CLAUDE_CODE_TMPDIR" && '
        f"(touch {shlex.quote(str(outside))} || true) && "
        "(touch .git/setup-marker || true) && echo ran >> ready"
    )
    write_config(tracked, f"[agents]\nsetup = {json.dumps(command)}\n")

    made = await git_service.start_worktree(started.repository, started.id)
    reused = await git_service.start_worktree(started.repository, started.id)

    assert (Path(made.path) / "ready").read_text() == "ran\n"
    assert (made.made, reused.made, made.path == reused.path) == (True, False, True)
    assert not outside.exists()
    assert not (Path(made.path) / ".git" / "setup-marker").exists()


@pytest.mark.parametrize(
    ("result", "event"),
    [(0, "finished"), (1, "failed"), (None, "timed_out"), ("cancel", "cancelled")],
)
async def test_setup_records_progress_without_exposing_the_command(
    composed: CheckService,
    activity: ActivityService,
    started: Ticket,
    tracked: Path,
    monkeypatch: pytest.MonkeyPatch,
    result: int | str | None,
    event: str,
) -> None:
    write_config(tracked, "[agents]\nsetup='private-command'\nsetup_timeout=301\n")
    runner = AsyncMock(return_value=result)
    if result == "cancel":
        runner.side_effect = asyncio.CancelledError()
    monkeypatch.setattr(composed._runner, "run", runner)
    if result == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await composed.worktree_setup(started.repository, tracked, started.id)
    else:
        outcome = await composed.worktree_setup(started.repository, tracked, started.id)
        assert outcome.code == result
    assert runner.await_args is not None
    assert runner.await_args.args[-1] == 301
    events = await activity.list_activity(started.id, kinds=["setup.started", f"setup.{event}"])
    assert sorted(item.kind for item in events.items) == sorted(["setup.started", f"setup.{event}"])
    assert all(item.data == {"timeout_seconds": 301} for item in events.items)


async def test_failed_setup_warms_a_fresh_clone_for_the_same_ticket(
    composed: CheckService, started: Ticket, tracked: Path, tmp_path: Path
) -> None:
    command = (
        'store="$pnpm_config_store_dir"; test -n "$store" || exit 9; '
        'test "$store" = "$npm_config_store_dir" || exit 8; '
        'if test ! -f "$store/package"; then mkdir -p "$store" && touch "$store/package"; '
        "exit 7; fi"
    )
    write_config(tracked, f"[agents]\nsetup = {json.dumps(command)}\n")
    for attempt, expected in enumerate((7, 0)):
        tree = tmp_path / f"clone {attempt}"
        tree.mkdir()
        (tree / "pnpm-lock.yaml").touch()
        result = await composed.worktree_setup(started.repository, tree, started.id)
        assert result.code == expected
        assert not list(tree.glob(".factory-pnpm-*"))


async def test_bug_blueprint_runs_the_original_case_and_binds_the_pass_to_the_head(
    composed: CheckService,
    tickets: TicketService,
    tracked: Path,
    state: Path,
    tmp_path: Path,
    settings: Settings,
    uow: UnitOfWork,
) -> None:
    ticket = await tickets.create(
        NewTicket(repository=tracked.name, title="Wrong total", type="bug", labels=["ui"]),
        by="owner",
    )
    ticket = await tickets.set_branch(ticket.id, "ticket/defect", by="owner")
    git(tracked, "switch", "-c", ticket.branch)
    path = "tests/test_total.py"
    expected = "total should be 15"
    before = commit(
        tracked,
        "Reproduce",
        **{
            path: "from pathlib import Path\ndef test_total():\n"
            "    page = Path('checkout.html').read_text()\n"
            f"    assert '<output>15</output>' in page, {expected!r}\n",
            "checkout.html": "<output>40</output>",
        },
    )
    git(tracked, "switch", "main")
    python = shlex.quote(sys.executable)
    config = f"""[checks]
command = 'echo suite'
[[blueprints]]
profile = 'bug-fix'
label = 'ui'
regression = '{python} "{tmp_path}/verifier/gate_spec_lock.py" candidate'
"""
    write_config(tracked, config)
    assert "reproduction" in await composed.blueprint_guidance(ticket.id, "spec", before)
    with pytest.raises(ConflictError, match="expected-failure request"):
        await composed.blueprint_guidance(ticket.id, "build", before)
    owner = tmp_path / "verifier"
    owner.mkdir()
    for filename in ("gate_spec_lock.py", "gate_delta.py"):
        shutil.copyfile(
            Path(__file__).resolve().parents[3] / "scripts" / filename, owner / filename
        )
    executable = script(owner / "verify", f'exec {python} "{owner}/gate_spec_lock.py" prove "$@"')
    requests = state / "blueprint-requests"
    requests.mkdir(parents=True)
    (requests / f"{tracked.name}.json").write_text(
        json.dumps({"argv": [str(executable), "--check", f"{path}::test_total", expected]})
    )
    assert await composed.prepare_build(ticket.id)
    await composed.verify_build(ticket.id, before)
    assert "sealed" in await composed.blueprint_guidance(ticket.id, "build", before)
    red = await composed.run_now(await composed.start(ticket.id))
    assert red.verdict is Verdict.FAILED, Path(red.log_path).read_text()
    with pytest.raises(ConflictError, match="passing regression"):
        await composed.blueprint_guidance(ticket.id, "review", before)
    git(tracked, "switch", ticket.branch)
    fixed = commit(tracked, "Correct total", **{"checkout.html": "<output>15</output>"})
    git(tracked, "switch", "main")
    write_config(tracked, config)
    green = await composed.run_now(await composed.start(ticket.id))
    assert green.verdict is Verdict.PASSED, Path(green.log_path).read_text()
    assert "suite" in Path(green.log_path).read_text()
    own = settings.model_copy(update={"state_dir": state})
    resources = Resources(own, create_engine(own), uow, BackgroundTasks())
    restarted = build_services(resources, IDLE_MODULES).get(CheckService)
    assert "original reproduction" in await restarted.blueprint_guidance(ticket.id, "review", fixed)
    assert await composed.verdict(tracked.name, ticket.id, fixed) == "passed"
    assert await composed.verdict(tracked.name, ticket.id, before) != "passed"
    write_config(tracked, "[checks]\ncommand = 'true'\n")
    assert await composed.verdict(tracked.name, ticket.id, fixed) == "failed"


async def test_formatting_uses_the_owner_command_and_refuses_a_failed_writer(
    settings: Settings, uow: UnitOfWork, state: Path, started: Ticket, tracked: Path, tmp_path: Path
) -> None:
    own = settings.model_copy(update={"state_dir": state})
    services = build_services(
        Resources(own, create_engine(own), uow, BackgroundTasks()), IDLE_MODULES
    )
    checks = services.get(CheckService)
    info = await services.get(GitService).start_worktree(started.repository, started.id)
    tree = Path(info.path)
    base = git(tree, "rev-parse", "HEAD")
    original = commit(
        tree,
        "Build",
        **{"work.txt": "raw\n", ".code-factory/config.toml": "[checks]\nformat='exit 0'\n"},
    )
    outside = tmp_path / "must-not-write"
    common = "[checks]\ncommand='true'\nformat_check='grep formatted work.txt'\n"
    write_config(tracked, common + "format='exit 8'\n")
    args = (started.repository, info.name, info.branch, base)
    with pytest.raises(ConflictError, match="formatting failed"):
        await checks.format_build(*args)
    assert git(tree, "rev-parse", "HEAD") == original
    command = f"(touch {shlex.quote(str(outside))} || true) && echo formatted > work.txt"
    write_config(tracked, common + f"format={json.dumps(command)}\n")
    await checks.format_build(*args)
    assert not outside.exists()
    assert git(tree, "rev-parse", "HEAD^") == original
    assert git(tree, "show", "HEAD:work.txt") == "formatted"

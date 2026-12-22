"""Runs of `[checks] main` on the default branch: when one is due, its record, the merge search."""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from checks_support import REPO, Clock, write_config
from code_factory.checks.cli import EXIT_NO_VERDICT, _main
from code_factory.checks.models import ApplySetup
from code_factory.checks.routes import apply_setup, setup_report, setup_result, verify_setup
from code_factory.checks.service import CheckService, environment
from code_factory.git.service import GitService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnavailableError,
)
from code_factory.settings.service import SettingsService
from code_factory.tickets.models import Ticket
from git_support import commit, git

MAIN_ONLY = "[checks]\nmain = 'test ! -e broken.txt'\n[agents]\nsandbox = false\n"


def merge_feature(root: Path, name: str, **files: str) -> str:
    """A `--no-ff` merge of a branch with one commit into main, pushed; the merge commit."""
    git(root, "checkout", "-q", "-b", name)
    commit(root, f"Work of {name}", **files)
    git(root, "checkout", "-q", "main")
    git(root, "merge", "-q", "--no-ff", "-m", f"Merge branch '{name}'", name)
    git(root, "push", "-q", "origin", "main")
    git(root, "fetch", "-q", "origin")
    return git(root, "rev-parse", "HEAD")


async def test_no_run_is_due_without_a_main_command(checks: CheckService, root: Path) -> None:
    write_config(root, "[checks]\ncommand = 'true'\n")
    assert await checks.due_main(REPO) is None


async def test_a_run_is_due_on_the_tip_until_one_is_recorded_and_again_on_a_new_tip(
    checks: CheckService, root: Path
) -> None:
    write_config(root, MAIN_ONLY)
    tip = git(root, "rev-parse", "origin/main")
    assert await checks.due_main(REPO) == tip
    await checks.run_now(await checks.start_main(REPO))
    assert await checks.due_main(REPO) is None
    moved = merge_feature(root, "more", **{"more.txt": "x\n"})
    assert await checks.due_main(REPO) == moved


async def test_keeper_checks_the_selected_commit_if_main_moves_before_queueing(
    checks: CheckService, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_config(root, MAIN_ONLY)
    original = git(root, "rev-parse", "origin/main")
    due_main = checks.due_main

    async def advance_after_selection(repository: str) -> str | None:
        selected = await due_main(repository)
        merge_feature(root, "next", **{"next.txt": "new tip"})
        return selected

    monkeypatch.setattr(checks, "due_main", advance_after_selection)
    await checks.tick()
    (queued,) = await checks.recent_runs(subject="main")
    assert queued.commit == original
    assert await checks.main_check_status(REPO, original) == "queued"
    assert await checks.main_check_status(REPO, git(root, "rev-parse", "origin/main")) is None
    await checks.run_now(queued.id)
    assert await checks.main_check_status(REPO, original) == "passed"
    assert await due_main(REPO) == git(root, "rev-parse", "origin/main")


async def test_keeper_checks_consecutive_merges_in_first_parent_order(
    checks: CheckService, root: Path
) -> None:
    write_config(root, MAIN_ONLY)
    await checks.run_now(await checks.start_main(REPO))
    first = merge_feature(root, "first", first="one")
    second = merge_feature(root, "second", second="two")

    for expected in (first, second):
        await checks.tick()
        queued = (await checks.recent_runs(subject="main"))[0]
        assert queued.commit == expected
        await checks.run_now(queued.id)
        assert await checks.main_check_status(REPO, expected) == "passed"
    assert await checks.due_main(REPO) is None


async def test_no_run_of_main_is_due_while_a_ticket_check_is_queued(
    checks: CheckService, started: Ticket, root: Path
) -> None:
    write_config(root, "[checks]\ncommand = 'true'\nmain = 'true'\n[agents]\nsandbox = false\n")
    assert await checks.due_main(REPO) is not None
    await checks.start(started.id)
    assert await checks.due_main(REPO) is None


async def test_a_run_of_main_is_recorded_and_a_second_one_queued_is_refused(
    checks: CheckService, root: Path
) -> None:
    write_config(root, MAIN_ONLY)
    check_id = await checks.start_main(REPO)
    with pytest.raises(ConflictError, match="main's run is already queued"):
        await checks.start_main(REPO)
    await checks.run_now(check_id)
    (record,) = await checks.main_records()
    assert (record.repository, record.commit, record.exit_code, record.passed) == (
        REPO,
        git(root, "rev-parse", "origin/main"),
        0,
        git(root, "rev-parse", "origin/main"),
    )


async def test_a_main_run_without_the_main_command_is_refused_naming_the_key(
    checks: CheckService, root: Path
) -> None:
    write_config(root, "[checks]\ncommand = 'true'\n")
    with pytest.raises(BadRequestError, match=r"no \[checks\] main command"):
        await checks.start_main(REPO)


async def test_a_failing_main_blames_the_first_merge_whose_tree_fails(
    checks: CheckService, root: Path
) -> None:
    write_config(root, MAIN_ONLY)
    await checks.run_now(await checks.start_main(REPO))
    first = merge_feature(root, "alpha", **{"alpha.txt": "a\n"})
    breaking = merge_feature(root, "beta", **{"broken.txt": "b\n"})
    last = merge_feature(root, "gamma", **{"gamma.txt": "c\n"})
    assert len({first, breaking, last}) == 3
    await checks.run_now(await checks.start_main(REPO))
    (record,) = await checks.main_records()
    assert (record.commit, record.exit_code != 0) == (last, True)
    assert (record.broken_by, record.searched) == (breaking, True)
    assert record.passed != last


async def test_main_is_left_to_a_runner_that_offered_until_its_offer_is_600_seconds_old(
    checks: CheckService, root: Path, clock: Clock
) -> None:
    write_config(root, MAIN_ONLY)
    assert await checks.claim_for_runner("r1", [REPO]) is not None
    assert await checks.due_main(REPO) is None
    clock.after(seconds=599)
    assert await checks.due_main(REPO) is None
    clock.after(seconds=1)
    assert await checks.due_main(REPO) == git(root, "rev-parse", "origin/main")


async def test_setup_check_reproduces_a_wrong_working_directory_before_a_ticket(
    checks: CheckService, root: Path
) -> None:

    commit(root, "Put the manifest in the app folder", **{"app/package.json": "{}"})
    git(root, "push", "origin", "main")
    git(root, "fetch", "origin")
    write_config(
        root,
        """[agents]
sandbox = false
[checks]
main = 'test -f package.json || { echo "missing root package.json"; exit 1; }'
""",
    )
    queued = await verify_setup(REPO, checks)
    assert queued.state == "queued"
    assert (await setup_report(REPO, checks)).latest_check_id == queued.id
    await checks.run_now(queued.id)
    failed = await setup_result(REPO, queued.id, checks)
    assert failed.verdict == "failed"
    assert "missing root package.json" in failed.diagnostic
    assert failed.finished_at is not None
    assert (await setup_report(REPO, checks)).latest_check_id == failed.id
    with pytest.raises(NotFoundError):
        await setup_result("another-project", queued.id, checks)
    write_config(
        root, "[agents]\nsandbox = false\n[checks]\nmain = 'cd app && test -f package.json'\n"
    )
    assert (await setup_report(REPO, checks)).latest_check_id is None
    retry = await verify_setup(REPO, checks)
    await checks.run_now(retry.id)
    passed = await setup_result(REPO, retry.id, checks)
    assert passed.commit == failed.commit
    assert passed.verdict == "passed"
    assert passed.diagnostic == ""
    assert (await setup_report(REPO, checks)).latest_check_id == passed.id
    original = await setup_result(REPO, queued.id, checks)
    assert original.diagnostic == failed.diagnostic


async def test_setup_report_reads_only_committed_regular_manifests(
    checks: CheckService, root: Path
) -> None:
    (root / "package.json").symlink_to("web/package.json")
    tip = merge_feature(
        root,
        "frontend",
        **{
            "web/package.json": '{"scripts":{"test":"touch marker"},"dependencies":{"vue":"3"}}',
            "web/pnpm-lock.yaml": "",
            "pyproject.toml": " " * 262145,
            ".agents/skills/ui/SKILL.md": "example",
            ".github/workflows/test.yml": "",
            **{f"z{i}/go.mod": "" for i in range(8)},
        },
    )
    (root / "web/package.json").write_text("{}")
    write_config(root, MAIN_ONLY)
    report = await setup_report(REPO, checks)
    assert report.commit == tip
    assert report.main_check
    assert not report.ticket_check
    assert report.skills == 1
    assert report.ci == ("GitHub Actions",)
    assert len(report.projects) == 8
    assert report.omitted == 2
    assert report.projects[0].warning
    assert report.projects[1].commands == ("pnpm run test",)
    assert "marker" not in report.model_dump_json()
    assert not (root / "web/marker").exists()


async def test_setup_report_without_default_branch(
    checks: CheckService, git_service: GitService, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_config(root, "[checks]\ncommand = 'true'\n[agents]\nship = false\n")
    monkeypatch.setattr(git_service, "base_tip", AsyncMock(return_value=None))
    report = await setup_report(REPO, checks)
    assert report.commit is None
    assert not report.ships
    assert report.projects == ()
    assert report.ticket_check
    assert not report.main_check


async def test_apply_requires_exact_reviewed_tip_and_preserves_owner_files(
    checks: CheckService, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(environment, "find_program", AsyncMock(return_value=Path("/tools")))
    tip = merge_feature(root, "starter", **{"go.mod": "module demo", "main.go": "package main"})
    report = await setup_report(REPO, checks)
    assert report.recommendation is not None
    text = report.recommendation.config
    request = ApplySetup(commit=tip, config=text)
    for changed in (
        ApplySetup(commit="stale", config=text),
        ApplySetup(commit=tip, config="custom"),
    ):
        with pytest.raises(ConflictError, match="Scan again"):
            await apply_setup(REPO, changed, checks)
    target = root / ".code-factory/config.toml"
    assert not target.exists()
    queued = await apply_setup(REPO, request, checks)
    assert queued.commit == tip
    assert target.read_text() == text
    write_config(root, MAIN_ONLY)
    with pytest.raises(ConflictError, match="Scan again"):
        await apply_setup(REPO, request, checks)
    assert target.read_text() == MAIN_ONLY


@pytest.mark.usefixtures("tracked")
async def test_unreadable_project_tree_is_not_treated_as_empty(git_service: GitService) -> None:
    with pytest.raises(UnavailableError, match="complete repository tree"):
        await git_service.regular_file_sizes(REPO, "missing-revision")


async def test_config_created_after_preview_is_preserved(root: Path, uow: UnitOfWork) -> None:
    settings = SettingsService(uow)
    assert await settings.can_create_config(root)
    write_config(root, MAIN_ONLY)
    with pytest.raises(ConflictError, match="Could not create"):
        await settings.create_config(root, "replacement")
    assert (root / ".code-factory/config.toml").read_text() == MAIN_ONLY


async def test_missing_tool_stops_apply_before_writing_and_rechecks_the_preview(
    checks: CheckService, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tip = merge_feature(
        root, "python", **{"pyproject.toml": "[tool.pytest.ini_options]", "app.py": "pass"}
    )
    missing: set[str] = set()

    async def lookup(name: str, *_args: object, **_kwargs: object) -> Path | None:
        return None if name in missing else Path("/tools") / name

    monkeypatch.setattr(environment, "find_program", lookup)
    preview = await setup_report(REPO, checks)
    assert preview.recommendation is not None
    assert "pytest" in preview.environment.found
    missing.add("pytest")
    request = ApplySetup(commit=tip, config=preview.recommendation.config)
    with pytest.raises(ConflictError, match="pytest"):
        await apply_setup(REPO, request, checks)
    assert not (root / ".code-factory/config.toml").exists()
    assert not await checks.recent_runs(subject="main")
    missing.clear()
    assert (await apply_setup(REPO, request, checks)).commit == tip


async def test_environment_checks_no_registry_or_custom_script_contents(
    checks: CheckService, root: Path
) -> None:
    merge_feature(
        root,
        "node",
        **{
            "package.json": '{"dependencies":{"private":"1"}}',
            ".npmrc": "registry=https://private.invalid",
            ".nvmrc": "unavailable",
        },
    )
    write_config(root, "[checks]\nmain = 'npm test && ./custom hidden-argument'\n")
    report = await setup_report(REPO, checks)
    messages = " ".join(report.environment.advice)
    assert "private packages" in messages
    assert "Custom commands" in messages
    assert "Node packages" in messages
    assert ".nvmrc" in messages
    assert "private.invalid" not in report.model_dump_json()
    assert "hidden-argument" not in report.model_dump_json()


async def test_only_host_setup_and_engine_are_checked_for_container(
    checks: CheckService, root: Path
) -> None:
    write_config(
        root,
        """[checks]
main = 'pytest'
container = 'python'
container_engine = 'uninstalled-fixture-engine'
[agents]
setup = 'npm ci'
""",
    )
    result = (await setup_report(REPO, checks)).environment
    assert "container engine" in result.missing
    tools = set(result.missing + result.found)
    assert "pytest" not in tools
    assert {"srt", "node", "npm"} <= tools
    assert "uninstalled-fixture-engine" not in result.model_dump_json()


async def test_main_health_does_not_replace_a_project_verdict(
    checks: CheckService, root: Path
) -> None:
    write_config(root, MAIN_ONLY)
    await checks.run_now(await checks.start_main(REPO))
    (passed,) = await checks.main_records()
    write_config(root, MAIN_ONLY + "setup = 'exit 1'\n")
    assert await checks.due_main(REPO) == passed.commit
    await checks.run_now(await checks.start_main(REPO))
    assert (await checks.main_records())[0] == passed
    (incident,) = await checks.failing_default_branches()
    assert not incident.project_failure
    assert incident.step == "setup"
    assert await checks.due_main(REPO) is None
    write_config(root, MAIN_ONLY)
    await checks.run_now(await checks.start_main(REPO))
    assert not await checks.failing_default_branches()


async def test_lagging_peer_cannot_queue_a_predecessor_of_a_checked_tip(
    checks: CheckService, root: Path
) -> None:
    write_config(root, MAIN_ONLY)
    old = git(root, "rev-parse", "origin/main")
    moved = merge_feature(root, "forward", **{"more.txt": "new"})
    await checks.run_now(await checks.start_main(REPO))
    git(root, "update-ref", "refs/remotes/origin/main", old)
    assert await checks.due_main(REPO) is None
    with pytest.raises(ConflictError):
        await checks.start_main(REPO, old, automatic=True)
    assert await checks.main_check_status(REPO, moved) == "passed"


async def test_cli_reports_duplicate_main_without_a_traceback(
    checks: CheckService, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_config(root, MAIN_ONLY)
    await checks.start_main(REPO)
    assert await _main(checks, REPO, None) == EXIT_NO_VERDICT
    assert "already queued" in capsys.readouterr().err

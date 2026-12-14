"""A blueprint cannot silently lose its proof when a board changes configuration."""

import json
from pathlib import Path

import pytest

from checks_support import REPO, write_config
from code_factory.checks.models import Verdict
from code_factory.checks.service import CheckService
from code_factory.platform.errors import ConflictError
from code_factory.tickets.models import NewTicket, Ticket
from code_factory.tickets.service import TicketService
from git_support import git
from ticket_values import OWNER

PROFILE = """
[[blueprints]]
profile = 'bug-fix'
label = 'ui'
regression = 'verify'
"""
CHECKS = "[checks]\ncommand = 'true'\n"


@pytest.fixture
async def defect(tickets: TicketService, root: Path) -> Ticket:
    made = await tickets.create(
        NewTicket(repository=REPO, title="Wrong balance", type="bug", labels=["ui"]), by=OWNER
    )
    git(root, "branch", "bug")
    return await tickets.set_branch(made.id, "bug", by=OWNER)


async def test_invalid_or_conflicting_settings_hold_dispatch(
    checks: CheckService, defect: Ticket, root: Path
) -> None:
    assert not await checks.configured(REPO)
    assert not await checks.configured(REPO, defect.id)
    assert await checks.blueprint_guidance(defect.id, "spec", "") == ""
    write_config(root, PROFILE)
    assert await checks.configured(REPO, defect.id)
    with pytest.raises(ConflictError, match="requires a label"):
        await checks.prepare_build(defect.id)
    write_config(root, CHECKS + PROFILE + PROFILE)
    with pytest.raises(ConflictError, match="multiple blueprints"):
        await checks.prepare_build(defect.id)
    write_config(root, CHECKS + PROFILE.replace("label", "typo"))
    with pytest.raises(ConflictError, match="invalid blueprint"):
        await checks.prepare_build(defect.id)
    write_config(root, CHECKS + PROFILE + "[agents]\nsandbox=false\n")
    with pytest.raises(ConflictError, match="sandboxed checks"):
        await checks.prepare_build(defect.id)


async def test_owner_request_is_required_and_invalid_defaults_are_never_installed(
    checks: CheckService, defect: Ticket, root: Path, state: Path
) -> None:
    write_config(root, CHECKS + PROFILE)
    assert await checks.configured(REPO, defect.id)
    assert await checks.blueprint_guidance(defect.id, "split", "") == ""
    with pytest.raises(ConflictError, match="register an owner"):
        await checks.prepare_build(defect.id)
    default = state / "blueprint-requests" / f"{REPO}.json"
    default.parent.mkdir(parents=True)
    default.write_text("{}")
    with pytest.raises(ConflictError, match="cannot install"):
        await checks.prepare_build(defect.id)
    request = state / "spec-lock-requests" / f"{defect.id}.json"
    assert not request.exists()
    request.parent.mkdir(parents=True)
    request.write_text(json.dumps({"argv": ["/owner/missing"]}))
    with pytest.raises(ConflictError, match="install the spec verifier"):
        await checks.prepare_build(defect.id)
    with pytest.raises(ConflictError, match="sealed expected-failure receipt"):
        await checks.blueprint_guidance(defect.id, "build", "head")


async def test_a_green_result_predating_the_blueprint_is_insufficient(
    checks: CheckService, defect: Ticket, root: Path
) -> None:
    write_config(root, CHECKS + "[agents]\nsandbox = false\n")
    head = git(root, "rev-parse", defect.branch)
    first = await checks.run_now(await checks.start(defect.id))
    assert first.verdict is Verdict.PASSED
    write_config(root, CHECKS + PROFILE)
    assert await checks.verdict(REPO, defect.id, head) == "missing"
    row = await checks.run_now(await checks.start(defect.id))
    assert row.verdict is Verdict.FAILED
    assert "register an owner" in Path(row.log_path).read_text()
    write_config(root, "")
    assert await checks.configured(REPO, defect.id)

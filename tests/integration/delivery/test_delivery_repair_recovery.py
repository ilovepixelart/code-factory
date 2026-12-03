"""Reconcile a repair push after a restart, with real Git refs and PostgreSQL state."""

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import cast, override
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI

from code_factory.delivery.ports import DeliveryPorts
from code_factory.delivery.service import DeliveryService
from code_factory.delivery.service.neighbours import GitAdapter, MergePolicyAdapter, TicketsAdapter
from code_factory.follower.rules.queue import ready
from code_factory.follower.service.neighbours import BoardAdapter
from code_factory.git.service import GitService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.repository import RunRepository
from code_factory.stages.service import StageService
from code_factory.tickets.models import NewTicket, Review, Ticket
from code_factory.tickets.service import ReviewService, TicketService
from delivery_fakes import START, URL, Clock, Fakes, Places, ScriptedGh, pull_answer
from git_support import commit, git, make_repo
from runs_values import a_run

BRANCH = "ticket/repair"
REPAIR = "d1d2d3d4d5d6"
OLD_REVIEW = "a1a2a3a4a5a6"
NEW_REVIEW = "b1b2b3b4b5b6"
RECOVERED = "Recovered accepted repair push confirmed by origin"


class PowerLossError(RuntimeError):
    """The upstream Git operation already completed when the service stops."""


class CountingGit(GitAdapter):
    def __init__(self, services: Services) -> None:
        super().__init__(services)
        self.pushes: list[str] = []
        self.interrupt = False
        self.interrupt_before = False

    @override
    async def push(self, repository: str, commit: str, branch: str) -> None:
        if self.interrupt_before:
            self.interrupt_before = False
            raise PowerLossError
        await super().push(repository, commit, branch)
        self.pushes.append(commit)
        if self.interrupt:
            self.interrupt = False
            raise PowerLossError


@dataclass
class Interruption:
    uow: UnitOfWork
    services: Services
    root: Path
    ticket: Ticket
    gh: ScriptedGh
    clock: Clock
    fakes: Fakes
    git: CountingGit
    ports: DeliveryPorts
    before: str
    repair: str

    async def approve(self, run: str, head: str) -> None:
        async with self.uow() as session:
            await RunRepository(session).insert(
                a_run(
                    self.ticket.number,
                    run,
                    stage="review",
                    head=head,
                    started_at=self.clock(),
                    ended_at=self.clock(),
                    exit_code=0,
                )
            )
        review = Review(verdict="pass", summary="Reviewed the exact commit.")
        await self.services.get(ReviewService).submit_review(
            self.ticket.id, review, by=f"run:{run}"
        )
        await self.services.get(StageService).apply_review(self.ticket.id, run, head)


@pytest.fixture
async def interrupted(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path, request: pytest.FixtureRequest
) -> Interruption:
    services = cast("Services", app.state.services)
    root = make_repo(tmp_path)
    (root / ".code-factory").mkdir()
    (root / ".code-factory/config.toml").write_text("[agents]\nreview = true\n")
    await services.get(RepositoryService).track(root)
    tickets = services.get(TicketService)
    made = await tickets.create(NewTicket(repository="sample", title="Repair"), by="owner")
    ticket = await tickets.set_branch(made.id, BRANCH, by="owner")
    git(root, "checkout", "-b", BRANCH)
    before = commit(root, "Initial implementation", **{"sample.py": "label = 'old'\n"})
    transport = CountingGit(services)
    ticket_port = TicketsAdapter(services)
    fakes = Fakes(ticket=await ticket_port.get(ticket.id))
    gh, clock = ScriptedGh(), Clock()
    ports = DeliveryPorts(
        tickets=ticket_port,
        git=transport,
        places=Places(fakes),
        checks=fakes,
        policy=MergePolicyAdapter(services),
    )
    delivery = DeliveryService(uow, ports, gh, clock=clock)
    red = pull_answer(head=before)
    red["statusCheckRollup"] = [
        {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"}
    ]
    gh.answer(("pr", "list"), [])
    gh.answer(("pr", "create"), URL)
    gh.answer(("pr", "view"), red)
    assert (await delivery.ship(ticket.id)).shipped
    pull = await delivery.pull(ticket.id)
    assert pull is not None
    stages = services.get(StageService)
    assert (
        await stages.begin_fix_round(ticket.id, before, "ci", run_id=REPAIR)
    ).outcome == "started"
    repair = commit(root, "Correct label", **{"sample.py": "label = 'new'\n"})
    async with uow() as session:
        await RunRepository(session).insert(
            a_run(ticket.number, REPAIR, commits=[repair], exit_code=0, ended_at=clock())
        )
    before_send = getattr(request, "param", "") == "before-send"
    transport.interrupt_before = before_send
    transport.interrupt = not before_send

    current = await ticket_port.get(ticket.id)
    with pytest.raises(PowerLossError):
        await delivery.ship_added(pull, current)

    held = await delivery.pull(ticket.id)
    assert held is not None
    assert (held.head, held.shipped_head) == (before, before)
    return Interruption(
        uow, services, root, ticket, gh, clock, fakes, transport, ports, before, repair
    )


@pytest.mark.parametrize("stale", [False, True], ids=["tracked", "stale-tracking-ref"])
async def test_restart_recovers_the_accepted_push_once_and_requires_a_new_review(
    interrupted: Interruption, *, stale: bool
) -> None:
    trial = interrupted
    ticket = trial.ticket
    if stale:
        git(trial.root, "update-ref", f"refs/remotes/origin/{BRANCH}", trial.before)
    tracked = git(trial.root, "rev-parse", f"refs/remotes/origin/{BRANCH}")
    assert tracked == (trial.before if stale else trial.repair)
    assert (
        await trial.services.get(GitService).remote_tip(ticket.repository, BRANCH) == trial.repair
    )
    stages = trial.services.get(StageService)
    await stages.declare(ticket.id, "build", "owner")
    await trial.approve(OLD_REVIEW, trial.before)
    restarted = DeliveryService(trial.uow, trial.ports, trial.gh, clock=trial.clock)

    steps = ("refresh_pulls", "ship_added", "merge_finished")
    assert (await restarted.run_pass(steps)).steps == {
        "refresh_pulls": "0 read",
        "ship_added": "1 pushed",
        "merge_finished": "0 merged",
    }
    assert trial.git.pushes == [trial.before, trial.repair]
    pull = await restarted.pull(ticket.id)
    assert pull is not None
    assert (pull.head, pull.shipped_head) == (trial.before, trial.repair)

    trial.clock.now = START + timedelta(seconds=11)
    trial.gh.answer(("pr", "view"), pull_answer(head=trial.repair))
    for _ in range(3):
        assert (await restarted.run_pass(steps)).steps["merge_finished"] == "0 merged"
    assert not any(call[:2] == ["pr", "merge"] for call in trial.gh.calls)
    await trial.approve(NEW_REVIEW, trial.repair)
    await stages.declare(ticket.id, "review", "owner")
    trial.gh.answer(("pr", "merge"), "")
    # The forge accepted the merge before the board persisted its ticket update.
    with (
        patch.object(TicketsAdapter, "record_merged", AsyncMock(side_effect=PowerLossError)),
        pytest.raises(PowerLossError),
    ):
        await restarted.run_pass(steps)
    trial.gh.answer(("pr", "view"), pull_answer(head=trial.repair, state="MERGED"))
    trial.clock.now += timedelta(seconds=61)
    restarted = DeliveryService(trial.uow, trial.ports, trial.gh, clock=trial.clock)
    await restarted.run_pass(steps)
    assert (await restarted.run_pass(steps)).steps["merge_finished"] == "0 merged"
    assert [call for call in trial.gh.calls if call[:2] == ["pr", "merge"]] == [
        ["pr", "merge", URL, "--merge", "--match-head-commit", trial.repair]
    ]
    events = (await restarted.events([ticket.id]))[ticket.id]
    assert [(e.url, e.head) for e in events if e.kind == "pull_request"] == [(URL, trial.before)]
    assert [(e.url, e.head, e.reason) for e in events if e.kind == "branch_pushed"] == [
        (URL, trial.repair, RECOVERED)
    ]
    assert sum(call[:2] == ["pr", "create"] for call in trial.gh.calls) == 1
    assert trial.fakes.queued == [(ticket.id, trial.before), (ticket.id, trial.repair)]
    stages = trial.services.get(StageService)
    assert (await stages.begin_fix_round(ticket.id, trial.before, "ci")).outcome == "given"
    assert [(r.head, r.run_id) for r in (await stages.ledger(ticket.id)).rounds] == [
        (trial.before, REPAIR)
    ]
    assert (await stages.assess(ticket.id)).stage == "merged"
    [card] = await BoardAdapter(trial.services).cards()
    assert card.stage == "merged"
    assert not ready(card)
    # Replaying the confirmed delivery must respect a later explicit owner move.
    await stages.declare(ticket.id, "build", "owner")
    await TicketsAdapter(trial.services).record_merged(ticket.id)
    assert (await stages.assess(ticket.id)).stage == "build"
    async with trial.uow() as session:
        assert await RunRepository(session).commit_producers(
            ticket.repository, ticket.id, trial.repair
        ) == [REPAIR]


async def test_a_pending_push_does_not_overwrite_an_unrelated_origin_head(
    interrupted: Interruption,
) -> None:
    trial = interrupted
    root, ticket = trial.root, trial.ticket
    git(root, "checkout", "--detach", trial.before)
    unrelated = commit(
        root, "Owner advanced branch elsewhere", **{"sample.py": "label = 'owner'\n"}
    )
    git(root, "push", "origin", f"{unrelated}:refs/heads/owner")
    bare = root.parent / "sample-origin.git"
    git(root, f"--git-dir={bare}", "update-ref", f"refs/heads/{BRANCH}", unrelated, trial.repair)
    git(root, "checkout", BRANCH)
    git(root, "update-ref", f"refs/remotes/origin/{BRANCH}", trial.before)

    restarted = DeliveryService(trial.uow, trial.ports, trial.gh, clock=trial.clock)
    replayed = await restarted.run_pass(("ship_added", "merge_finished"))

    assert replayed.steps == {"ship_added": "0 pushed", "merge_finished": "0 merged"}
    assert trial.git.pushes == [trial.before, trial.repair]
    assert await trial.services.get(GitService).remote_tip(ticket.repository, BRANCH) == unrelated
    pull = await restarted.pull(ticket.id)
    assert pull is not None
    assert pull.shipped_head == trial.before
    events = (await restarted.events([ticket.id]))[ticket.id]
    assert not any(e.kind == "branch_pushed" for e in events)


@pytest.mark.parametrize("interrupted", ["before-send"], indirect=True)
async def test_a_persisted_attempt_can_still_push_when_origin_holds_the_previous_head(
    interrupted: Interruption,
) -> None:
    trial = interrupted
    ticket = trial.ticket
    restarted = DeliveryService(trial.uow, trial.ports, trial.gh, clock=trial.clock)
    origin = trial.services.get(GitService)
    assert await origin.remote_tip(ticket.repository, BRANCH) == trial.before

    assert (await restarted.run_pass(("ship_added",))).steps == {"ship_added": "1 pushed"}
    assert (await restarted.run_pass(("ship_added",))).steps == {"ship_added": "0 pushed"}
    assert await origin.remote_tip(ticket.repository, BRANCH) == trial.repair
    assert trial.git.pushes == [trial.before, trial.repair]
    events = (await restarted.events([ticket.id]))[ticket.id]
    assert [(e.head, e.reason) for e in events if e.kind == "branch_pushed"] == [(trial.repair, "")]

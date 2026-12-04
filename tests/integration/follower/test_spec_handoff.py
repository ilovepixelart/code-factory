"""Exercise the real scheduler, git and ticket handoff with a scripted harness."""

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI

from code_factory.delivery.service.neighbours import TicketsAdapter
from code_factory.follower.service import FollowerService, QueueService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.adapters.processes import ProcessRegistry
from code_factory.runs.service import RunService
from code_factory.stages.service import StageService
from code_factory.talk.models import Reply
from code_factory.talk.service import TalkService
from code_factory.tickets.models import DocumentName, DocumentWrite, NewTicket
from code_factory.tickets.service import ActivityService, DocumentService, TicketService
from git_support import git, make_repo
from runs_fakes import Fakes

REQUIREMENTS = (
    "## Requirements\n\n| ID | Requirement | Named check |\n|---|---|---|\n"
    "| R1 | The label stays readable. | test_label |\n"
)
SPEC = "## Blast radius\n\nLabel formatting only.\n"
PIN_NOTE = "Spec is ready. Move the ticket to Build to continue."


@pytest.fixture
async def services(app: FastAPI, tmp_path: Path, uow: UnitOfWork) -> Services:
    services = cast("Services", app.state.services)
    await services.get(RepositoryService).track(make_repo(tmp_path, "sample"))
    real = services.get(RunService)
    scripted = Fakes(tmp_path)
    scripted.agents.script = "exit 0"
    ports = replace(
        real._ports, agents=scripted.agents, tokens=scripted.tokens, teams=scripted.teams
    )
    runs = RunService(uow, ports, ProcessRegistry(), state_dir=tmp_path / "state")
    services.add(RunService, runs)
    return services


async def settle(runs: RunService, run_id: str) -> None:
    async with asyncio.timeout(10):
        for _ in range(1_000):
            if runs.exit_path(run_id).is_file():
                break
            await asyncio.sleep(0.01)
    await runs.collect()


def commit_file(tree: Path, name: str, content: str) -> None:
    (tree / name).write_text(content)
    git(tree, "add", name)
    git(tree, "commit", "-m", f"Add {name}")


async def assert_build_evidence(
    services: Services, ticket: str, tree: Path, *, built: bool
) -> None:
    stages = services.get(StageService)
    await stages.observe([ticket])
    assert (await stages.assess(ticket)).work_done is built
    assert (
        await TicketsAdapter(services).is_incomplete_head(ticket, git(tree, "rev-parse", "HEAD"))
        is not built
    )


@pytest.mark.parametrize("pinned", [False, True], ids=["automatic", "owner-pin"])
async def test_an_answer_resumes_spec_before_the_build_handoff(
    services: Services, *, pinned: bool
) -> None:
    tickets = services.get(TicketService)
    stages = services.get(StageService)
    follower = services.get(FollowerService)
    runs = services.get(RunService)
    talk = services.get(TalkService)
    documents = services.get(DocumentService)
    ticket = await tickets.create(
        NewTicket(repository="sample", title="Readable label"), by="owner"
    )
    if pinned:
        await stages.declare(ticket.id, "spec", "owner")

    started = await follower.run_pass(("start_queued",))
    assert started.steps["start_queued"] == "1 started of 1 planned", await services.get(
        QueueService
    ).plan()
    (first,) = await runs.runs_on_ticket(ticket.id)
    assert first.stage == "spec"
    await documents.write_document(
        ticket.id, DocumentName.REQUIREMENTS, DocumentWrite(content=REQUIREMENTS), by=first.id
    )
    question = await talk.ask(ticket.id, "Which label is relevant?", [], by=first.id)
    await settle(runs, first.id)
    await stages.observe([ticket.id])

    assert (await stages.assess(ticket.id)).stage == "spec"
    if not pinned:
        assert (await tickets.get(ticket.id)).branch == ""
        activity = await services.get(ActivityService).list_activity(ticket.id, kinds=["stage"])
        assert not activity.items
    await follower.run_pass(("start_queued",))
    assert len(await runs.runs_on_ticket(ticket.id)) == 1

    await talk.answer(question.question_id, Reply(text="Shipping."), by="owner", channel="http")
    await follower.run_pass(("start_queued",))
    second, _ = await runs.runs_on_ticket(ticket.id)
    assert second.stage == "spec"
    assert second.worktree == first.worktree
    await documents.write_document(
        ticket.id, DocumentName.SPEC, DocumentWrite(content=SPEC), by=second.id
    )
    tree = Path(second.worktree)
    commit_file(
        tree,
        "label.test.js",
        "import assert from 'node:assert/strict'\n"
        "import { label } from './label.js'\n"
        "assert.equal(label, 'Shipping')\n",
    )
    await settle(runs, second.id)
    await assert_build_evidence(services, ticket.id, tree, built=False)
    await follower.run_pass(("start_queued",))

    if pinned:
        assert (await stages.assess(ticket.id)).declared == "spec"
        assert len(await runs.runs_on_ticket(ticket.id)) == 2
        assert (await services.get(QueueService).plan())[ticket.id] == PIN_NOTE
        await stages.move(ticket.id, "build", "owner")
        await follower.run_pass(("start_queued",))

    latest, *_ = await runs.runs_on_ticket(ticket.id)
    assert (await stages.assess(ticket.id)).stage == "build"
    assert latest.stage == "build"
    assert latest.worktree == second.worktree
    commit_file(tree, "label.js", "export const label = 'Shipping'\n")
    await settle(runs, latest.id)
    await assert_build_evidence(services, ticket.id, tree, built=True)


async def test_answer_resumes_a_build_that_committed_independent_work(services: Services) -> None:
    ticket = await services.get(TicketService).create(
        NewTicket(repository="sample", title="Readable label"), by="owner"
    )
    documents = services.get(DocumentService)
    for name, body in ((DocumentName.REQUIREMENTS, REQUIREMENTS), (DocumentName.SPEC, SPEC)):
        await documents.write_document(ticket.id, name, DocumentWrite(content=body), by="owner")
    runs, talk = services.get(RunService), services.get(TalkService)
    follower = services.get(FollowerService)
    (first,) = (await runs.start(ticket.id, stage="build")).runs
    tree = Path(first.worktree)
    commit_file(tree, "version.txt", "2\n")
    question = await talk.ask(
        ticket.id, "Which label should users see?", [], by=first.id, run_id=first.id
    )
    await settle(runs, first.id)
    await assert_build_evidence(services, ticket.id, tree, built=False)
    await follower.run_pass(("start_queued",))
    assert len(await runs.runs_on_ticket(ticket.id)) == 1
    await talk.answer(question.question_id, Reply(text="Online"), by="owner", channel="http")
    await follower.run_pass(("start_queued",))
    second, _ = await runs.runs_on_ticket(ticket.id)
    assert second.stage == "build"
    commit_file(Path(second.worktree), "label.txt", "Online\n")
    await settle(runs, second.id)
    await assert_build_evidence(services, ticket.id, tree, built=True)

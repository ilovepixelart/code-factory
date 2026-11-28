"""Resume local merge effects after an upstream success with no saved response."""

from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import cast, override

import pytest
from fastapi import FastAPI

from code_factory.delivery.adapters.gh import GhResult
from code_factory.delivery.models import MergeRefusedError
from code_factory.delivery.ports import Candidate, DeliveryPorts
from code_factory.delivery.rules import reduce_pull
from code_factory.delivery.service import DeliveryService
from code_factory.delivery.service.neighbours import GitAdapter
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import UnavailableError
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.tickets.models import Ticket
from delivery_fakes import START, TIP, URL, Clock, Fakes, Places, ScriptedGh, pull_answer
from git_support import git, make_repo


class MergeInterruptedError(RuntimeError):
    """The host accepted the command before the local process exited."""


class Host(ScriptedGh):
    outcome = ""
    failed_message = "HTTP 503"
    observed: dict[str, object]

    @override
    async def run(self, root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        result = await super().run(root, argv, stdin)
        if list(argv[:2]) != ["pr", "merge"] or not self.outcome:
            return result
        self.answer(("pr", "view"), self.observed)
        if self.outcome == "interrupt":
            raise MergeInterruptedError
        if self.outcome == "already-merged":
            return GhResult(ok=True, stdout="", stderr="Pull request o/r#9 was already merged")
        return GhResult(ok=False, stdout="", stderr=self.failed_message)


class Local(Fakes):
    landed = False
    pull_state = ""
    fail_catch_up = False
    fail_ticket_update = False

    @override
    async def record_merged(self, ticket_id: str) -> None:
        if self.fail_ticket_update:
            raise UnavailableError("ticket store is temporarily unavailable")
        self.landed = True

    @override
    async def record_pull(self, ticket_id: str, url: str, state: str) -> None:
        self.pull_state = state

    @override
    async def catch_up(self, repository: str) -> None:
        if self.fail_catch_up:
            raise UnavailableError("origin is temporarily unavailable")
        await super().catch_up(repository)


@pytest.fixture
def local(ticket: Ticket) -> Local:
    return Local(
        ticket=Candidate(
            id=ticket.id, repository="sample", title="Fix", branch="ticket/fix", column="build"
        )
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def host(uow: UnitOfWork, local: Local, clock: Clock) -> Host:
    gh = Host()
    gh.answer(("pr", "list"), [])
    gh.answer(("pr", "create"), URL + "\n")
    gh.answer(("pr", "view"), pull_answer())
    gh.observed = pull_answer(state="MERGED")
    assert (await board(uow, local, gh, clock).ship(local.ticket.id)).shipped
    return gh


def board(uow: UnitOfWork, local: Local, host: Host, clock: Clock) -> DeliveryService:
    ports = DeliveryPorts(
        tickets=local, git=local, checks=local, places=Places(local), policy=local
    )
    return DeliveryService(uow, ports, host, clock=clock)


@pytest.mark.parametrize("by", ["", "owner:alex"], ids=["automatic", "owner"])
async def test_a_restart_records_one_exact_merge_and_retries_its_checkout_update(
    uow: UnitOfWork, local: Local, host: Host, clock: Clock, *, by: str
) -> None:
    ticket_id = local.ticket.id
    host.outcome = "interrupt"
    # GitHub's clock has only second precision and may differ from the board's clock.
    host.observed["mergedAt"] = (START - timedelta(seconds=2)).isoformat()
    initial = board(uow, local, host, clock)
    with pytest.raises(MergeInterruptedError):
        await initial.merge(ticket_id, by=by)
    assert not local.landed

    restarted = board(uow, local, host, clock)
    local.fail_catch_up = not by
    local.fail_ticket_update = bool(by)
    # Owner recovery exercises the live terminal check before the periodic refresh is due.
    clock.now = START + timedelta(seconds=1 if by else 61)
    await restarted.run_pass()
    assert local.landed is (not by)
    assert local.pull_state == "merged"
    assert local.caught_up == []
    stored = await restarted.pull(ticket_id)
    assert stored is not None
    assert (stored.state, stored.head) == ("merged", TIP)
    assert (
        await restarted.record_reading(
            ticket_id, local.ticket.repository, URL, reduce_pull(pull_answer())
        )
        is None
    )

    again = board(uow, local, host, clock)
    local.fail_catch_up = False
    local.fail_ticket_update = False
    clock.now += timedelta(seconds=61)
    for _ in range(3):
        await again.run_pass()
    assert local.landed
    assert local.caught_up == ["sample"]
    events = (await again.events([ticket_id]))[ticket_id]
    assert [(e.by, e.head, e.to_base) for e in events if e.kind == "merge_started"] == [
        (by, TIP, "main")
    ]
    assert [(e.by, e.head, e.url) for e in events if e.kind == "merged_pull_request"] == [
        ("github", TIP, URL)
    ]
    assert [call for call in host.calls if call[:2] == ["pr", "merge"]] == [
        ["pr", "merge", URL, "--merge", "--match-head-commit", TIP]
    ]


async def test_a_merge_without_factory_intent_keeps_its_external_attribution(
    uow: UnitOfWork, local: Local, host: Host, clock: Clock
) -> None:
    host.answer(("pr", "view"), host.observed)
    clock.now = START + timedelta(seconds=61)
    restarted = board(uow, local, host, clock)
    await restarted.run_pass()

    assert local.pull_state == "merged"
    assert not local.landed
    assert not local.caught_up
    assert not any(
        e.kind == "merged_pull_request"
        for e in (await restarted.events([local.ticket.id]))[local.ticket.id]
    )


@pytest.mark.parametrize(
    ("field", "wrong"),
    [("headRefOid", "b" * 40), ("baseRefName", "release"), ("url", URL + "1")],
)
async def test_a_mismatched_merge_read_cannot_confirm_a_failed_command(  # noqa: PLR0913
    uow: UnitOfWork, local: Local, host: Host, clock: Clock, *, field: str, wrong: str
) -> None:
    host.outcome = "uncertain"
    host.observed[field] = wrong
    service = board(uow, local, host, clock)
    with pytest.raises(MergeRefusedError, match="HTTP 503"):
        await service.merge(local.ticket.id)

    clock.now = START + timedelta(seconds=61)
    await board(uow, local, host, clock).run_pass(("refresh_pulls",))
    assert not local.landed
    assert not local.caught_up
    assert not any(
        e.kind == "merged_pull_request"
        for e in (await service.events([local.ticket.id]))[local.ticket.id]
    )


async def test_an_external_merge_after_a_final_refusal_does_not_recover_the_attempt(
    uow: UnitOfWork, local: Local, host: Host, clock: Clock
) -> None:
    host.outcome = "uncertain"
    host.failed_message = "HTTP 422"
    host.observed = pull_answer()
    service = board(uow, local, host, clock)
    with pytest.raises(MergeRefusedError, match="HTTP 422"):
        await service.merge(local.ticket.id)

    host.answer(("pr", "view"), pull_answer(state="MERGED"))
    clock.now = START + timedelta(seconds=61)
    await board(uow, local, host, clock).run_pass()

    assert local.pull_state == "merged"
    assert not local.landed
    assert not local.caught_up
    assert not any(
        e.kind == "merged_pull_request"
        for e in (await service.events([local.ticket.id]))[local.ticket.id]
    )


async def test_git_adapter_reports_fetch_failure_for_later_retry(
    app: FastAPI, tmp_path: Path
) -> None:
    root = make_repo(tmp_path)
    services = cast("Services", app.state.services)
    await services.get(RepositoryService).track(root)
    adapter = GitAdapter(services)
    git(root, "remote", "set-url", "origin", str(tmp_path / "missing.git"))

    with pytest.raises(UnavailableError, match=r"missing.git"):
        await adapter.catch_up(root.name)


@pytest.mark.parametrize(
    "mismatch",
    [{}, {"headRefOid": "b" * 40}, {"baseRefName": "release"}, {"url": URL + "1"}],
    ids=["exact", "wrong-head", "wrong-base", "wrong-url"],
)
async def test_a_successful_already_merged_warning_is_still_only_an_observation(
    uow: UnitOfWork, local: Local, host: Host, clock: Clock, *, mismatch: dict[str, str]
) -> None:
    host.outcome = "already-merged"
    host.observed.update(mismatch)
    service = board(uow, local, host, clock)
    if not mismatch:
        assert (await service.merge(local.ticket.id, by="owner:alex")).head == TIP
    else:
        with pytest.raises(MergeRefusedError, match="was already merged"):
            await service.merge(local.ticket.id, by="owner:alex")

    events = (await service.events([local.ticket.id]))[local.ticket.id]
    confirmed = [(event.by, event.head) for event in events if event.kind == "merged_pull_request"]
    assert confirmed == ([] if mismatch else [("github", TIP)])

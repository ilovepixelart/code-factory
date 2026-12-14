"""Refresh the real PR ledger against a timed, scripted GitHub."""

import asyncio
import json
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

import pytest

from code_factory.delivery.adapters.gh import GhResult
from code_factory.delivery.models import NotReadyError
from code_factory.delivery.ports import Candidate, DeliveryPorts
from code_factory.delivery.rules import reduce_pull
from code_factory.delivery.service import DeliveryService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import UnavailableError
from code_factory.tickets.models import NewTicket, Ticket
from code_factory.tickets.service import TicketService
from delivery_fakes import START, TIP, URL, Clock, Fakes, Places, ScriptedGh, pull_answer

NEW_HEAD = "b" * 40


class AfterPush(NamedTuple):
    delivery: DeliveryService
    gh: ScriptedGh
    clock: Clock
    fakes: Fakes


@pytest.fixture
async def pushed(uow: UnitOfWork, ticket: Ticket) -> AfterPush:
    gh, clock = ScriptedGh(), Clock()
    candidate = Candidate(
        id=ticket.id, repository="sample", title="Add x", branch="ticket/cf-1", column="build"
    )
    fakes = Fakes(ticket=candidate)
    ports = DeliveryPorts(
        tickets=fakes, git=fakes, checks=fakes, places=Places(fakes), policy=fakes
    )
    delivery = DeliveryService(uow, ports, gh, clock=clock)
    gh.answer(("pr", "list"), [])
    gh.answer(("pr", "create"), URL + "\n")
    gh.answer(("pr", "view"), pull_answer())
    assert (await delivery.ship(ticket.id)).shipped
    pull = await delivery.pull(ticket.id)
    assert pull is not None
    fakes.local_tip = NEW_HEAD
    gh.answer(("pr", "view"), pull_answer() | {"isDraft": True, "statusCheckRollup": []})
    assert await delivery.ship_added(pull, candidate)
    gh.calls.clear()
    return AfterPush(delivery, gh, clock, fakes)


async def test_a_recent_push_reads_the_head_and_checks_earlier_than_the_idle_cadence(
    pushed: AfterPush, tickets: TicketService
) -> None:
    delivery, gh, clock, fakes = pushed
    ticket = fakes.ticket
    idle = await tickets.create(NewTicket(repository="sample", title="Idle"), by="owner:owner")
    idle_url = URL + "0"
    await delivery.record_reading(idle.id, idle.repository, idle_url, reduce_pull(pull_answer()))
    refreshes: dict[str, list[int]] = {URL: [], idle_url: []}
    observed_heads: dict[str, int] = {}
    observed_checks: dict[str, int] = {}

    for seconds in range(2, 121, 2):
        clock.now = START + timedelta(seconds=seconds)
        live = pull_answer(head=NEW_HEAD if seconds >= 12 else TIP)
        if seconds < 25:
            live["statusCheckRollup"] = [{"__typename": "CheckRun", "status": "IN_PROGRESS"}]
        gh.answer(("pr", "view", URL), live)
        gh.answer(("pr", "view", idle_url), live | {"url": idle_url})
        await delivery.refresh_pulls()
        for call in gh.calls:
            refreshes[call[2]].append(seconds)
        gh.calls.clear()
        for pull in (await delivery.pulls([ticket.id, idle.id])).values():
            if pull.head == NEW_HEAD:
                observed_heads.setdefault(pull.url, seconds)
                if pull.ci == "passed":
                    observed_checks.setdefault(pull.url, seconds)

    assert observed_heads == {URL: 20, idle_url: 60}
    assert observed_checks == {URL: 30, idle_url: 60}
    assert refreshes == {URL: [10, 20, 30, 90], idle_url: [60, 120]}


async def test_a_recent_push_ignores_old_head_status_and_bounds_failed_refresh_attempts(
    pushed: AfterPush, caplog: pytest.LogCaptureFixture
) -> None:
    delivery, gh, clock, fakes = pushed
    ticket = fakes.ticket
    recorded = await delivery.pull(ticket.id)
    assert recorded is not None
    assert (recorded.head, recorded.shipped_head, recorded.draft, recorded.ci) == (
        TIP,
        NEW_HEAD,
        False,
        "passed",
    )
    caplog.set_level("INFO", logger="code_factory.delivery.service.base")

    clock.now = START + timedelta(seconds=10)
    assert sorted(await asyncio.gather(delivery.refresh_pulls(), delivery.refresh_pulls())) == [
        0,
        1,
    ]
    assert await delivery.pull(ticket.id) == recorded
    assert len(gh.calls) == 1
    gh.answer(("pr", "view"), "temporarily unavailable", ok=False)
    attempted = [10]
    for seconds in range(12, 121, 2):
        clock.now = START + timedelta(seconds=seconds)
        if await delivery.refresh_pulls():
            attempted.append(seconds)

    assert attempted == [10, 20, 30, 40, 50, 110]
    assert len(gh.calls) == len(attempted)
    assert await delivery.pull(ticket.id) == recorded
    records = [record for record in caplog.records if record.message == "delivery.pull_refresh"]
    assert len(records) == len(attempted)
    assert {vars(record)["ticket_id"] for record in records} == {ticket.id}
    assert [vars(record)["head"] for record in records] == [NEW_HEAD] * 5 + [TIP]
    assert {vars(record)["shipped_head"] for record in records} == {NEW_HEAD}


@pytest.mark.parametrize("delay", [10, 120], ids=["recent-push", "idle-poll"])
async def test_a_delayed_refresh_does_not_overwrite_a_newer_shipped_head(
    pushed: AfterPush, monkeypatch: pytest.MonkeyPatch, delay: int
) -> None:
    delivery, gh, clock, fakes = pushed
    ticket = fakes.ticket
    started, released = asyncio.Event(), asyncio.Event()
    original = gh.run

    async def delayed(root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        result = await original(root, argv, stdin)
        if not started.is_set():
            started.set()
            await released.wait()
        return result

    monkeypatch.setattr(gh, "run", delayed)
    clock.now = START + timedelta(seconds=delay)
    gh.answer(("pr", "view"), pull_answer(head=NEW_HEAD))
    refreshing = asyncio.create_task(delivery.refresh_pulls())
    try:
        async with asyncio.timeout(5):
            await started.wait()
        pull = await delivery.pull(ticket.id)
        assert pull is not None
        newer_head = "c" * 40
        clock.now += timedelta(seconds=1)
        fakes.local_tip = newer_head
        gh.answer(("pr", "view"), pull_answer(head=newer_head))
        assert await delivery.ship_added(pull, ticket)
    finally:
        released.set()
        refreshed = await refreshing

    assert refreshed == 1
    pull = await delivery.pull(ticket.id)
    assert pull is not None
    assert (pull.head, pull.shipped_head) == (newer_head, newer_head)


@pytest.mark.parametrize("configured", [True, False], ids=["green", "no-required-checks"])
async def test_merge_passes_skip_cached_red_and_check_the_exact_head_after_refresh(
    pushed: AfterPush, monkeypatch: pytest.MonkeyPatch, *, configured: bool
) -> None:
    delivery, gh, clock, fakes = pushed
    ticket = fakes.ticket
    red = pull_answer(head=NEW_HEAD)
    red["statusCheckRollup"] = [
        {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"}
    ]
    await delivery.record_reading(ticket.id, ticket.repository, URL, reduce_pull(red))

    async def configured_here(_repository: str, ticket_id: str) -> bool:
        assert ticket_id == ticket.id
        return configured

    monkeypatch.setattr(fakes, "configured", configured_here)
    gh.answer(("pr", "view", URL), red)
    steps = ("refresh_pulls", "merge_finished")
    for seconds in range(2, 11, 2):
        clock.now = START + timedelta(seconds=seconds)
        assert (await delivery.run_pass(steps)).steps == {
            "refresh_pulls": "0 read",
            "merge_finished": "0 merged",
        }
    assert not gh.calls

    live_fields = (
        "state,baseRefName,headRefOid,mergeStateStatus,isDraft,reviewDecision,statusCheckRollup"
    )
    live_view = ("pr", "view", URL, "--json", live_fields)
    with pytest.raises(NotReadyError, match="its pull request is not open and green"):
        await delivery.merge(ticket.id, by="owner")
    assert gh.calls == [list(live_view)]
    gh.calls.clear()

    clock.now = START + timedelta(minutes=1)
    green = pull_answer(head=NEW_HEAD)
    if not configured:
        fakes.checks_verdict = "missing"
        green["statusCheckRollup"] = []
    gh.answer(("pr", "view", URL), green)
    gh.answer(live_view, pull_answer(head="c" * 40))
    assert (await delivery.run_pass(steps)).steps == {
        "refresh_pulls": "1 read",
        "merge_finished": "0 merged",
    }
    assert len(gh.calls) == 2
    assert gh.calls[-1] == list(live_view)

    gh.calls.clear()
    gh.answer(live_view, green)
    merge = ("pr", "merge", URL, "--merge", "--match-head-commit", NEW_HEAD)
    gh.answer(merge)
    assert (await delivery.run_pass(steps)).steps == {
        "refresh_pulls": "0 read",
        "merge_finished": "1 merged",
    }
    assert gh.calls == [list(live_view), list(merge)]


async def test_refresh_continues_when_first_lookup_is_unavailable(
    pushed: AfterPush, tickets: TicketService, monkeypatch: pytest.MonkeyPatch
) -> None:
    delivery, gh, clock, _ = pushed
    other = await tickets.create(NewTicket(repository="sample", title="Second"), by="owner:owner")
    other_url = URL + "0"
    await delivery.record_reading(other.id, "sample", other_url, reduce_pull(pull_answer()))
    clock.now += timedelta(minutes=2)
    before = await delivery.open_pulls()
    calls: list[str] = []

    async def view(_root: Path, argv: Sequence[str]) -> GhResult:
        calls.append(argv[2])
        if len(calls) == 1:
            raise UnavailableError("lookup timed out")
        return GhResult(ok=True, stdout=json.dumps(pull_answer() | {"url": argv[2]}), stderr="")

    monkeypatch.setattr(gh, "run", view)
    report = await delivery.run_pass(("refresh_pulls",))
    assert report.steps == {"refresh_pulls": "1 read"}
    after = {pull.url: pull for pull in await delivery.open_pulls()}
    assert set(calls) == {pull.url for pull in before}
    assert after[calls[0]].read_at != clock.now
    assert after[calls[1]].read_at == clock.now


async def test_an_imported_opening_is_an_event_at_the_stated_time_for_that_ticket_only(
    pushed: AfterPush, tickets: TicketService
) -> None:
    delivery, _gh, _clock, fakes = pushed
    earlier = await tickets.create(
        NewTicket(repository="sample", title="Earlier"), by="owner:owner"
    )
    opened = START - timedelta(days=3)
    before = await delivery.events([fakes.ticket.id])

    await delivery.import_opened(earlier.id, URL + "7", TIP, opened)

    found = await delivery.events([earlier.id, fakes.ticket.id])
    assert [(e.kind, e.url, e.head, e.at) for e in found[earlier.id]] == [
        ("pull_request", URL + "7", TIP, opened)
    ]
    assert found[fakes.ticket.id] == before[fakes.ticket.id]

"""Recover intake and tracker links with real ticket and delivery storage after a restart."""

from datetime import timedelta
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import event

from code_factory.delivery.adapters.trackers import TrackerPage
from code_factory.delivery.models import Tracker, TrackerItem
from code_factory.delivery.ports import Candidate, DeliveryPorts, Switches
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.service import DeliveryService
from code_factory.delivery.service.neighbours import TicketsAdapter
from code_factory.follower.rules.queue import plan_queue
from code_factory.follower.service.neighbours import BoardAdapter
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import ConflictError
from code_factory.platform.services import Services
from code_factory.runs.service import RunService
from code_factory.tickets.models import NewTicket, TicketAddress, TicketFields
from code_factory.tickets.service import TicketService
from delivery_fakes import Clock, Fakes, Places, ScriptedGh, github_issues_page

REPO = "sample"
JIRA = "https://acme.atlassian.net"
ISSUE = JIRA + "/browse/APP-1"
BLOCKER = JIRA + "/browse/APP-2"
CHILD = TrackerItem(
    url=ISSUE, title="Ship gift cards", body="", labels=[], kind="feature", priority="", due="",
    parent=BLOCKER, blocked_by=[BLOCKER],
)  # fmt: skip
PARENT = CHILD.model_copy(
    update={"url": BLOCKER, "title": "Issue codes", "parent": "", "blocked_by": []}
)
TRACKER = Tracker(kind="jira", url=JIRA, key=SecretStr("k"))


class CrashError(RuntimeError):
    """Stop after the ticket commits, before delivery can record its id."""


@pytest.fixture
def trial(uow: UnitOfWork, tickets: TicketService) -> tuple[DeliveryService, Clock, ScriptedGh]:
    neighbours = Services()
    neighbours.add(TicketService, tickets)
    fakes = Fakes(
        ticket=Candidate(id="CF-1", repository=REPO, title="", branch="", column="spec"),
        switches=Switches(github_issues=True, trackers=(TRACKER,)),
    )
    ports = DeliveryPorts(
        tickets=TicketsAdapter(neighbours),
        git=fakes,
        places=Places(fakes),
        checks=fakes,
        policy=fakes,
    )
    clock, gh = Clock(), ScriptedGh()
    gh.answer(("api", "graphql"), github_issues_page([]))
    return DeliveryService(uow, ports, gh, clock=clock), clock, gh


def restart(service: DeliveryService, clock: Clock) -> DeliveryService:
    """Use a fresh service and a later poll over the existing committed facts."""
    clock.now += timedelta(seconds=61)
    return DeliveryService(service._uow, service._ports, service._gh, clock=clock)


@pytest.mark.parametrize("kind", ["github", "jira"])
async def test_a_committed_ticket_is_recovered_when_the_issue_disappears(
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    uow: UnitOfWork,
    tickets: TicketService,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    service, clock, gh = trial
    listing = [CHILD] if kind == "jira" else []
    source = ISSUE if kind == "jira" else "https://github.com/o/r/issues/4"
    issue: dict[str, object] = {
        "url": source, "title": "Ship gift cards", "body": "", "author": {"login": "dev"},
        "labels": {"nodes": []},
    }  # fmt: skip
    gh.answer(("api", "graphql"), github_issues_page([issue] if kind == "github" else []))
    gh.answer(("api", "repos/{owner}/{repo}/collaborators/dev/permission"), {"permission": "write"})

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage(listing, "")

    async def crash(*_args: object) -> bool:
        raise CrashError

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    with monkeypatch.context() as interrupted:
        interrupted.setattr(DeliveryRepository, "record_intake", crash)
        with pytest.raises(CrashError):
            await service.poll_intake(REPO)

    committed = await tickets.find_by_source(REPO, source)
    assert committed is not None
    gh.answer(("api", "graphql"), github_issues_page([]))
    listing.clear()

    assert await restart(service, clock).poll_intake(REPO) == []
    async with uow() as session:
        assert (await DeliveryRepository(session).imported_tickets(REPO))[source] == committed.id
    assert [t.id for t in await tickets.list() if t.source == source] == [committed.id]


@pytest.mark.parametrize("later", [False, True])
async def test_child_first_links_a_parent_and_blocker_even_when_the_child_disappears(
    app: FastAPI,
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    tickets: TicketService,
    monkeypatch: pytest.MonkeyPatch,
    *,
    later: bool,
) -> None:
    service, clock, _ = trial
    listing = [CHILD] if later else [CHILD, PARENT]

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage(listing, "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    child_id, *rest = await service.poll_intake(REPO)
    if later:
        child = await tickets.get(child_id)
        assert not child.parent
        assert not child.blocked_by
        listing = [PARENT]
        service = restart(service, clock)
        services = cast("Services", app.state.services)
        cards = await BoardAdapter(services).cards()
        (decision,) = plan_queue(cards, [], slots={REPO: 1}, overall=None, limits={})
        assert decision.id == child_id
        assert decision.reason == f"waiting for tracker blockers: {BLOCKER}"
        runs = services.get(RunService)
        assert await runs.start_refusal(child_id) == f"blocked by {BLOCKER}, which is not done"
        with pytest.raises(ConflictError, match="blocked by https://acme"):
            await runs.start(child_id)
        rest = await service.poll_intake(REPO)

    (parent_id,) = rest
    child = await tickets.get(child_id)
    assert child.parent == parent_id
    assert child.blocked_by == [parent_id]

    other = await tickets.create(NewTicket(repository=REPO, title="Owner dependency"), by="owner")
    await tickets.update(child_id, TicketFields(parent=other.id, blocked_by=[other.id]), by="owner")
    listing = [CHILD, PARENT]
    assert await restart(service, clock).poll_intake(REPO) == []
    edited = await tickets.get(child_id)
    assert edited.parent == other.id
    assert edited.blocked_by == [other.id]


@pytest.mark.parametrize("merge_first", [False, True], ids=["linked", "still-pending"])
async def test_a_finished_ticket_retains_each_tracker_blocker_transition_once(
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    tickets: TicketService,
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    merge_first: bool,
) -> None:
    service, clock, _ = trial
    listing = [CHILD]

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage(listing, "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    (child,) = await service.poll_intake(REPO)

    async def activity() -> list[dict[str, Any]]:
        response = await client.get(f"/api/tickets/{REPO}/{child}")
        assert response.status_code == 200
        return [a for a in response.json()["activity"] if a["kind"].startswith("intake.blocker_")]

    waiting = await activity()
    assert [(a["kind"], a["sentence"]) for a in waiting] == [
        ("intake.blocker_waiting", f"Waiting for tracker blocker {BLOCKER}")
    ]

    listing = [PARENT]
    if merge_first:
        blocker = (
            await tickets.create(
                NewTicket(repository=REPO, title="Issue codes", source=BLOCKER), by="intake"
            )
        ).id
        await tickets.set_merged(blocker, True, by="delivery")
        assert await activity() == waiting
        assert await restart(service, clock).poll_intake(REPO) == []
    else:
        (blocker,) = await restart(service, clock).poll_intake(REPO)
        assert await activity() == waiting
    assert (await tickets.get(child)).blocked_by == [blocker]

    await tickets.set_merged(blocker, True, by="delivery")
    await tickets.set_merged(blocker, True, by="delivery")
    await tickets.set_merged(child, True, by="delivery")
    listing = [CHILD, PARENT]
    assert await restart(service, clock).poll_intake(REPO) == []

    released, original_wait = await activity()
    assert original_wait == waiting[0]
    assert released["kind"] == "intake.blocker_released"
    assert released["sentence"] == f"Tracker blocker {blocker} completed ({BLOCKER})"
    assert released["at"] >= original_wait["at"]


async def test_legacy_source_conflict_recovers_a_trashed_ticket(
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    uow: UnitOfWork,
    tickets: TicketService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _ = trial
    old = await tickets.create(
        NewTicket(repository=REPO, title="Legacy orphan", source=ISSUE), by="intake"
    )
    async with tickets.unit([REPO], wait=2) as unit:
        assert await unit.trash(TicketAddress(repository=REPO, id=old.id))

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage([CHILD], "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    assert await service.poll_intake(REPO) == []
    async with uow() as session:
        assert (await DeliveryRepository(session).imported_tickets(REPO))[ISSUE] == old.id
    assert await tickets.find_by_source(REPO, ISSUE) is None


async def test_failed_github_listing_still_imports_a_jira_issue(
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    tickets: TicketService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, gh = trial
    gh.answer(("api", "graphql"), "temporary failure", ok=False)

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage([PARENT], "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    (ticket_id,) = await service.poll_intake(REPO)
    assert (await tickets.get(ticket_id)).source == BLOCKER


async def test_existing_receipt_acquires_identity_and_survives_rename(
    client: httpx.AsyncClient,
    tickets: TicketService,
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    monkeypatch: pytest.MonkeyPatch,
    uow: UnitOfWork,
) -> None:
    service, clock, _ = trial
    observed = PARENT

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage([observed], "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    (ticket,) = await service.poll_intake(REPO)
    observed = observed.model_copy(update={"namespace": JIRA, "external_id": "10002"})
    assert await restart(service, clock).poll_intake(REPO) == []
    observed = observed.model_copy(update={"url": JIRA + "/browse/NEW-2"})
    assert await restart(service, clock).poll_intake(REPO) == []
    async with uow() as session:
        assert await DeliveryRepository(session).imported_tickets(REPO) == {BLOCKER: ticket}
    response = await client.get(f"/api/tickets/{REPO}/{ticket}")
    assert response.status_code == 200
    assert response.json()["ticket"]["source"] == observed.url
    renamed = observed.url
    observed = CHILD.model_copy(
        update={
            "external_id": "10001",
            "namespace": JIRA,
            "parent": renamed,
            "blocked_by": [renamed],
        }
    )
    (child_id,) = await restart(service, clock).poll_intake(REPO)
    child = await tickets.get(child_id)
    assert child.parent == ticket
    assert child.blocked_by == [ticket]


async def test_crash_before_checkpoint_replays_page_without_filing_twice(
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    monkeypatch: pytest.MonkeyPatch,
    tickets: TicketService,
) -> None:
    service, clock, _ = trial
    cursors = []

    async def read(_tracker: Tracker, cursor: str) -> TrackerPage:
        cursors.append(cursor)
        return TrackerPage([PARENT], "") if cursor else TrackerPage([CHILD], "next-page")

    async def crash(*_args: object) -> None:
        raise CrashError

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    with monkeypatch.context() as interrupted:
        interrupted.setattr(DeliveryRepository, "advance_issue_cursor", crash)
        with pytest.raises(CrashError):
            await service._tracker_intake(REPO, TRACKER)

    assert await restart(service, clock)._tracker_intake(REPO, TRACKER) == []
    (parent,) = await restart(service, clock)._tracker_intake(REPO, TRACKER)
    assert cursors == ["", "", "next-page"]
    assert (await tickets.get(parent)).source == BLOCKER
    assert sorted(t.source for t in await tickets.list()) == sorted([BLOCKER, ISSUE])


async def test_reference_before_rename_resolves_only_after_target_is_imported(
    trial: tuple[DeliveryService, Clock, ScriptedGh],
    tickets: TicketService,
    monkeypatch: pytest.MonkeyPatch,
    uow: UnitOfWork,
) -> None:
    service, clock, _ = trial
    observed = CHILD.model_copy(
        update={"namespace": JIRA, "external_id": "1", "reference_ids": {BLOCKER: "2"}}
    )

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage([observed], "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)
    (child_id,) = await service.poll_intake(REPO)
    assert [ticket.id for ticket in await tickets.list()] == [child_id]
    async with uow() as session:
        assert await DeliveryRepository(session).pending_intake(REPO) == {}
    observed = PARENT.model_copy(
        update={"namespace": JIRA, "external_id": "2", "url": JIRA + "/browse/MOVED-2"}
    )
    (parent_id,) = await restart(service, clock).poll_intake(REPO)
    child = await tickets.get(child_id)
    assert child.parent == parent_id
    assert child.blocked_by == [parent_id]


async def test_shared_reference_uses_one_identity_lookup_and_retains_conflicts(
    uow: UnitOfWork,
) -> None:
    children = [
        CHILD.model_copy(
            update={
                "namespace": JIRA,
                "reference_ids": {BLOCKER: "parent-id"},
                "url": f"{ISSUE}-{i}",
                "external_id": f"child-{i}",
            }
        )
        for i in range(100)
    ]
    async with uow() as session:
        repo = DeliveryRepository(session)
        connection = await session.connection()
        lookups = []

        def observe(
            _conn: object,
            _cursor: object,
            statement: str,
            params: tuple[object, ...],
            *_args: object,
        ) -> None:
            if statement.startswith("SELECT") and "parent-id" in params:
                lookups.append(statement)

        event.listen(connection.sync_connection, "before_cursor_execute", observe)
        try:
            sources = await repo.bind_tracker_sources(REPO, "jira", children, Clock()())
        finally:
            event.remove(connection.sync_connection, "before_cursor_execute", observe)
        assert sources[BLOCKER] == BLOCKER
        assert len(lookups) == 1
        assert "delivery_intake.external_id != ''" in lookups[0]

    conflict = CHILD.model_copy(
        update={"namespace": JIRA, "reference_ids": {BLOCKER: "different-id"}}
    )
    async with uow() as session:
        repository = DeliveryRepository(session)
        now = Clock()()
        with pytest.raises(ConflictError, match="Ambiguous"):
            await repository.bind_tracker_sources(REPO, "jira", [children[0], conflict], now)


async def test_unchanged_page_reuses_receipts_and_promotes_referenced_targets(
    uow: UnitOfWork,
) -> None:
    child = CHILD.model_copy(
        update={"namespace": JIRA, "external_id": "child", "reference_ids": {BLOCKER: "parent"}}
    )
    parent = PARENT.model_copy(update={"namespace": JIRA, "external_id": "parent"})
    async with uow() as session:
        repo = DeliveryRepository(session)
        expected = await repo.bind_tracker_sources(REPO, "jira", [child], Clock()())
        conn = await session.connection()
        statements: list[str] = []

        def observe(_conn: object, _cursor: object, sql: str, *_args: object) -> None:
            statements.append(sql)

        event.listen(conn.sync_connection, "before_cursor_execute", observe)
        try:
            assert await repo.bind_tracker_sources(REPO, "jira", [child], Clock()()) == expected
        finally:
            event.remove(conn.sync_connection, "before_cursor_execute", observe)
        assert len(statements) == 2
        assert set(await repo.pending_intake(REPO)) == {ISSUE}
        await repo.bind_tracker_sources(REPO, "jira", [child, parent], Clock()())
        assert set(await repo.pending_intake(REPO)) == {ISSUE, BLOCKER}

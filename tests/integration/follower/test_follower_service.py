"""The follower pass over a real database, with fake neighbours; the leader lock over Postgres."""

import asyncio
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import override
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.checks.models import MainFailure
from code_factory.checks.service import CheckService
from code_factory.follower.models import ActiveRunFact, Card, PassReport, Planned
from code_factory.follower.ports import FollowerPorts
from code_factory.follower.repository import Leader
from code_factory.follower.rules.queue import Rule
from code_factory.follower.service import FollowerService, QueueService
from code_factory.follower.service.neighbours import BoardAdapter, FilingAdapter
from code_factory.follower.tables import QueuePlanRow
from code_factory.git.models import CheckoutBlockedError, SetupFailedError
from code_factory.metrics.service import MetricsService
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine, create_session_factory
from code_factory.platform.errors import ConflictError, DatabaseBusyError, DatabaseUnavailableError
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import Repair
from code_factory.team.service import TeamService
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from record_sql import recorded
from team_fakes import Fakes as TeamFakes
from team_values import agent

NOW = datetime(2026, 9, 21, 10, tzinfo=UTC)


class Fakes:
    def __init__(self, ids: list[str]) -> None:
        self.ids = ids
        self.started: list[tuple[str, str]] = []
        self.active_after_refusal: list[ActiveRunFact] = []
        self.active_snapshot: list[ActiveRunFact] = []
        self.refuse: dict[str, str] = {}
        self.filed: list[Mapping[str, object]] = []
        self.entries: list[Mapping[str, object]] = []
        self.failing: list[Mapping[str, object]] = []
        self.failed_runs: dict[str, int] = {}
        self.run_stage: dict[str, str] = {}

    async def cards(self) -> list[Card]:
        return [
            Card(
                id=i,
                repository="sample",
                stage="build",
                failures=self.failed_runs.get(i, 0),
                last_end=NOW,
                run_stage=self.run_stage.get(i, ""),
            )
            for i in self.ids
        ]

    async def active(self) -> list[ActiveRunFact]:
        return self.active_snapshot

    async def slots(self) -> dict[str, int]:
        return {"sample": 1}

    async def overall(self) -> int | None:
        return None

    async def limits(self) -> dict[str, int]:
        return {}

    async def rule(self, ids: list[str]) -> Rule:  # noqa: ARG002
        return lambda _card: ""

    async def collect(self) -> int:
        return 0

    async def keep(self) -> int:
        return 0

    async def observe(self) -> int:
        return 0

    async def start(
        self,
        ticket_id: str,
        stage: str,
        repair: Repair | None = None,  # noqa: ARG002
        *,
        expected_head: str = "",  # noqa: ARG002
        retry_run: str = "",  # noqa: ARG002
    ) -> None:
        if ticket_id in self.refuse:
            self.active_snapshot = self.active_after_refusal
            raise ConflictError(self.refuse[ticket_id])
        self.started.append((ticket_id, stage))

    async def repositories(self) -> list[str]:
        return ["sample"]

    async def recurring(self, repository: str) -> list[Mapping[str, object]]:  # noqa: ARG002
        return self.entries

    async def sources(self, repository: str) -> set[str]:  # noqa: ARG002
        return {str(f["source"]) for f in self.filed}

    async def file(self, repository: str, fields: Mapping[str, object]) -> str:  # noqa: ARG002
        self.filed.append(fields)
        return f"CF-{100 + len(self.filed)}"

    async def scorer_firings(self, repository: str) -> list[Mapping[str, object]]:  # noqa: ARG002
        return []

    async def retire_recovered(self, repository: str) -> None:
        pass

    async def failures(self, repositories: list[str]) -> dict[str, list[Mapping[str, object]]]:
        return {name: list(self.failing) for name in repositories}


@pytest.fixture
async def ids(tickets: TicketService) -> list[str]:
    made = [
        await tickets.create(NewTicket(repository="sample", title=f"T{n}"), by="owner")
        for n in (1, 2)
    ]
    return [t.id for t in made]


@pytest.fixture
def fakes(ids: list[str]) -> Fakes:
    return Fakes(ids)


@pytest.fixture
def follower(uow: UnitOfWork, fakes: Fakes) -> FollowerService:
    ports = FollowerPorts(board=fakes, work=fakes, filing=fakes)
    return FollowerService(uow, ports, QueueService(uow), clock=lambda: NOW)


async def test_the_first_planned_ticket_starts_and_the_rest_wait_on_the_slot(
    follower: FollowerService, fakes: Fakes, uow: UnitOfWork, ids: list[str]
) -> None:
    report = await follower.run_pass(("start_queued",))

    assert report.steps["start_queued"] == "1 started of 2 planned"
    assert fakes.started == [(ids[0], "build")]
    assert await QueueService(uow).plan() == {ids[0]: "", ids[1]: "sample 1 of 1"}


async def test_owner_action_is_visible_without_parsing_the_hold_text(
    uow: UnitOfWork,
    ids: list[str],
    client: httpx.AsyncClient,
    repositories: RepositoryService,
    tmp_path: Path,
) -> None:
    checkout = tmp_path / "sample"
    checkout.mkdir()
    await repositories.track(checkout)
    ticket = ids[0]
    path = f"/api/tickets/sample/{ticket}"
    hold = Planned(id=ticket, reason="Owner input needed", requires_owner=True)
    await QueueService(uow).write_decisions({ticket: hold}, NOW)
    held = (await client.get(path)).json()["card"]
    assert (held["queue_reason"], held["queue"]) == ("requires_owner", "Owner input needed")


@pytest.mark.parametrize("untrack", [False, True], ids=["slot-released", "checkout-untracked"])
async def test_releasing_the_only_slot_starts_the_waiting_ticket_and_clears_its_hold(  # noqa: PLR0913
    *,
    follower: FollowerService,
    fakes: Fakes,
    uow: UnitOfWork,
    ids: list[str],
    client: httpx.AsyncClient,
    repositories: RepositoryService,
    tmp_path: Path,
    untrack: bool,
) -> None:
    first, second = ids
    checkout = tmp_path / "sample"
    checkout.mkdir()
    await repositories.track(checkout)
    active = ActiveRunFact(repository="sample", ticket_id=first, stage="build", active=True)
    fakes.active_snapshot = [active]
    await follower.run_pass(("start_queued",))
    assert not fakes.started
    queue = QueueService(uow)
    assert await queue.plan() == {second: "sample 1 of 1"}
    assert await queue.owner_actions() == {}
    path = f"/api/tickets/sample/{second}"
    card = (await client.get(path)).json()["card"]
    assert card["queue_reason"] == "waiting_for_capacity"
    assert (await client.get("/api/inbox")).json()["stopped"] == []

    decisions = await queue.decisions()
    decisions[second] = decisions[second].model_copy(
        update={"reason": "Another build has the slot"}
    )
    await queue.write_decisions(decisions, NOW)
    reworded = (await client.get(path)).json()["card"]
    assert reworded["queue_decided_at"] == NOW.isoformat()
    assert (reworded["queue_reason"], reworded["queue"]) == (
        "waiting_for_capacity",
        "Another build has the slot",
    )
    assert (await client.get("/api/inbox")).json()["stopped"] == []

    if untrack:
        assert await repositories.untrack(checkout)
        card = (await client.get(path)).json()["card"]
        assert card["repository_path"] == ""
        assert "queue_reason" not in card
        assert "queue" not in card
        return

    fakes.active_snapshot.clear()
    fakes.ids = [second]
    await follower.run_pass(("start_queued",))
    assert fakes.started == [(second, "build")]
    assert await queue.plan() == {second: ""}
    assert "queue_reason" not in (await client.get(path)).json()["card"]
    fakes.active_snapshot = [active.model_copy(update={"ticket_id": second})]
    await follower.run_pass(("start_queued",))
    assert fakes.started == [(second, "build")]


async def test_a_review_role_due_starts_as_its_own_run_stage(
    follower: FollowerService, fakes: Fakes, ids: list[str]
) -> None:
    fakes.run_stage[ids[0]] = "security"

    await follower.run_pass(("start_queued",))

    assert fakes.started == [(ids[0], "security")]


async def test_a_build_needing_a_reader_can_start_with_only_a_spec_agent(
    follower: FollowerService, fakes: Fakes, uow: UnitOfWork, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticket, waiting = fakes.ids
    fakes.run_stage[ticket] = "read"
    team = TeamFakes()
    team.agents.agents = [agent("reader", "spec")]
    services = Services()
    services.add(TeamService, TeamService(uow, team.ports))
    monkeypatch.setattr(fakes, "rule", BoardAdapter(services).rule)

    report = await follower.run_pass(("start_queued",))

    assert report.steps["start_queued"] == "1 started of 2 planned"
    assert fakes.started == [(ticket, "read")]
    assert await QueueService(uow).plan() == {ticket: "", waiting: "sample 1 of 1"}


@pytest.mark.parametrize("already_running", [False, True])
async def test_a_refused_start_becomes_the_tickets_note(
    follower: FollowerService,
    fakes: Fakes,
    uow: UnitOfWork,
    already_running: bool,
) -> None:
    first, second = fakes.ids
    fakes.refuse[first] = "start refused"
    if already_running:
        fakes.active_after_refusal = [
            ActiveRunFact(repository="sample", ticket_id=first, stage="build", active=True)
        ]
    await follower.run_pass(("start_queued",))
    assert await QueueService(uow).owner_actions() == {first: "start refused"}
    assert fakes.started == ([] if already_running else [(second, "build")])
    assert await QueueService(uow).plan() == {
        first: "not started: start refused",
        second: "sample 1 of 1" if already_running else "",
    }


@pytest.mark.parametrize("error", [DatabaseBusyError, DatabaseUnavailableError])
async def test_database_start_failure_is_retried_without_an_owner_action(
    follower: FollowerService,
    fakes: Fakes,
    uow: UnitOfWork,
    monkeypatch: pytest.MonkeyPatch,
    error: type[DatabaseBusyError | DatabaseUnavailableError],
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(fakes, "start", AsyncMock(side_effect=error("temporary database failure")))
        report = await follower.run_pass(("start_queued",))
    assert report.failed_steps == ("start_queued",)
    assert "temporary database failure" in report.steps["start_queued"]
    assert await QueueService(uow).owner_actions() == {}
    await follower.run_pass(("start_queued",))
    assert fakes.started == [(fakes.ids[0], "build")]


async def test_a_ticket_whose_run_just_failed_waits_and_the_next_one_starts(
    follower: FollowerService, fakes: Fakes, uow: UnitOfWork, ids: list[str]
) -> None:
    fakes.failed_runs[ids[0]] = 1

    await follower.run_pass(("start_queued",))

    assert fakes.started == [(ids[1], "build")]
    plan = await QueueService(uow).plan()
    assert plan[ids[0]] == "tried again at 10:00:10 UTC, after 1 failed run"


async def test_a_ticket_no_longer_queued_leaves_the_plan(
    follower: FollowerService, fakes: Fakes, uow: UnitOfWork, ids: list[str]
) -> None:
    await follower.run_pass(("start_queued",))
    fakes.ids = [ids[1]]

    await follower.run_pass(("start_queued",))

    assert list(await QueueService(uow).plan()) == [ids[1]]


async def test_owner_action_can_change_without_changing_the_display_note(
    uow: UnitOfWork, tickets: TicketService
) -> None:
    ticket = await tickets.create(NewTicket(repository="sample", title="Retry"), by="owner")
    queue = QueueService(uow)
    notes = {ticket.id: "not started: waiting for capacity"}
    await queue.write(notes, NOW)
    assert await queue.owner_actions() == {}
    await queue.write(notes, NOW, owner={ticket.id})
    assert await queue.owner_actions() == {ticket.id: "waiting for capacity"}
    await queue.write(notes, NOW)
    assert await queue.owner_actions() == {}


async def test_queue_writes_keep_unchanged_timestamps_and_remove_departed_tickets(
    uow: UnitOfWork, tickets: TicketService
) -> None:
    same, changed, departed, joined = [
        await tickets.create(NewTicket(repository="sample", title=f"Queue {n}"), by="owner")
        for n in range(4)
    ]
    queue = QueueService(uow)
    await queue.write({same.id: "same", changed.id: "old", departed.id: "gone"}, NOW)

    later = NOW + timedelta(minutes=1)
    await queue.write({same.id: "same", changed.id: "", joined.id: "new"}, later)

    async with uow() as session:
        rows = await session.scalars(select(QueuePlanRow))
        assert {row.ticket_number: (row.note, row.planned_at) for row in rows} == {
            same.number: ("same", NOW),
            changed.number: ("", later),
            joined.number: ("new", later),
        }


async def test_an_empty_board_clears_old_notes_without_reading_scheduling_facts(
    follower: FollowerService, fakes: Fakes, uow: UnitOfWork, ids: list[str]
) -> None:
    queue = QueueService(uow)
    await queue.write({ids[0]: "was queued"}, NOW)
    fakes.ids = []

    async def unexpected() -> list[ActiveRunFact]:
        pytest.fail("an empty board cannot use active-run facts")

    fakes.active = unexpected

    report = await follower.run_pass(("start_queued",))

    assert report.steps["start_queued"] == "0 started of 0 planned"
    assert await queue.plan() == {}


async def test_a_recurring_entry_is_filed_once_per_period(
    follower: FollowerService, fakes: Fakes
) -> None:
    fakes.entries = [{"title": "Rotate keys", "every": "month", "type": "upgrade"}]

    await follower.run_pass(("file_recurring",))
    await follower.run_pass(("file_recurring",))

    assert [f["source"] for f in fakes.filed] == ["recurring:Rotate keys@2026-09"]


async def test_a_breakage_is_filed_once_however_often_it_is_reported(
    follower: FollowerService, fakes: Fakes
) -> None:
    bug = {"title": "r: main fails", "type": "bug", "source": "main:abc"}
    fakes.failing = [bug, bug]

    await follower.run_pass(("file_failures",))
    await follower.run_pass(("file_failures",))

    assert [f["source"] for f in fakes.filed] == ["main:abc"]


async def test_failure_filing_reads_one_snapshot_per_pass_and_scopes_sources_by_repository(
    uow: UnitOfWork,
    tickets: TicketService,
    fakes: Fakes,
    tmp_path: Path,
    connection: AsyncConnection,
) -> None:
    services = Services()
    repos = RepositoryService(uow)
    checks = AsyncMock(spec=CheckService)
    metrics = AsyncMock(spec=MetricsService)
    services.add(RepositoryService, repos)
    services.add(CheckService, checks)
    services.add(MetricsService, metrics)
    services.add(TicketService, tickets)
    filing = FilingAdapter(services)
    ports = FollowerPorts(board=fakes, work=fakes, filing=filing)
    follower = FollowerService(uow, ports, QueueService(uow))
    assert await follower._file_failures() == "0 filed"
    checks.failing_default_branches.assert_not_awaited()
    for name in ("api", "web"):
        await repos.track(tmp_path / name)
    failure = MainFailure(
        repository="web",
        commit="abc",
        exit_code=1,
        step="unit",
        at=NOW,
        reason="",
        log="",
        tail="",
        passed="",
        broken_by="",
        ticket="",
    )
    checks.failing_default_branches.return_value = [
        failure,
        failure,
        failure.model_copy(update={"repository": "unknown"}),
        failure.model_copy(update={"repository": "api", "step": "setup"}),
    ]
    metrics.recent_reverts.return_value = [
        Mock(repository="api", title="Change", branch="topic", ticket=None),
        Mock(repository="web", title="Change", branch="topic", ticket=None),
    ]
    assert await follower._file_failures() == "3 filed"
    checks.failing_default_branches.assert_awaited_once()
    metrics.recent_reverts.assert_awaited_once_with(["api", "web"])
    assert await filing.sources("web") == {"main:abc", "revert:topic"}
    assert await filing.sources("api") == {"revert:topic"}
    checks.main_records.return_value = []
    checks.failing_default_branches.return_value = []
    assert await follower._file_failures() == "0 filed"
    checks.main_records.assert_awaited_once()
    assert metrics.recent_reverts.await_count == 2
    incident = await tickets.find_by_source("web", "main:abc")
    assert incident is not None
    await tickets.archive(incident.id, by="owner")
    metrics.recent_reverts.return_value = []
    with recorded(connection) as statements:
        assert await follower._file_failures() == "0 filed"
    checks.main_records.assert_awaited_once()
    assert sum("FROM tickets " in s for s in statements) == 1
    assert await filing.sources("web") == {"main:abc", "revert:topic"}


async def test_a_failing_step_does_not_stop_the_pass(
    follower: FollowerService, fakes: Fakes
) -> None:
    async def broken() -> int:
        raise ConflictError("stages could not be read")

    fakes.observe = broken

    report = await follower.run_pass(("observe", "file_recurring"))

    assert report.steps == {
        "observe": "failed: stages could not be read",
        "file_recurring": "0 filed",
    }
    assert report.failed_steps == ("observe",)


async def test_the_follower_retries_leadership_after_a_connection_error(
    follower: FollowerService, fakes: Fakes
) -> None:
    attempts = 0

    async def lead() -> bool:
        nonlocal attempts
        attempts += 1
        if attempts == 3:
            raise asyncio.CancelledError
        follower.wake()
        if attempts == 1:
            raise ConnectionError("database unavailable")
        return True

    with pytest.raises(asyncio.CancelledError):
        await follower.run(2.0, lead)

    assert attempts == 3
    assert fakes.started == [(fakes.ids[0], "build")]


async def test_only_one_leader_holds_the_lock_until_it_lets_go(
    settings: Settings,
    migrated: None,  # noqa: ARG001  # the database exists
) -> None:
    engine = create_engine(settings)
    first, second = Leader(engine), Leader(engine)
    try:
        assert await first.lead()
        assert not await second.lead()
        await first.let_go()
        assert await second.lead()
    finally:
        await first.let_go()
        await second.let_go()
        await engine.dispose()


async def test_an_invalidated_leader_reacquires_instead_of_assuming_it_still_leads(
    settings: Settings,
    migrated: None,  # noqa: ARG001
) -> None:
    engine = create_engine(settings)
    first, second = Leader(engine), Leader(engine)
    try:
        assert await first.lead()
        assert first._connection is not None
        await first._connection.invalidate()
        assert await second.lead()
        assert not await first.lead()
        await second.let_go()
        assert await first.lead()
    finally:
        await first.let_go()
        await second.let_go()
        await engine.dispose()


async def test_leaders_of_two_schemas_both_lead(settings: Settings, migrated: None) -> None:  # noqa: ARG001
    here = create_engine(settings)
    other = f"lead_{uuid.uuid4().hex[:10]}"
    async with here.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{other}"'))
    elsewhere = create_engine(settings.model_copy(update={"db_schema": other}))
    first, second = Leader(here), Leader(elsewhere)
    try:
        assert await first.lead()
        assert await second.lead()
    finally:
        await first.let_go()
        await second.let_go()
        await elsewhere.dispose()
        async with here.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{other}"'))
        await here.dispose()


async def test_each_installation_can_lead_on_the_same_database(
    settings: Settings,
    migrated: None,  # noqa: ARG001
) -> None:
    engine = create_engine(settings)
    alice, duplicate, bob = (Leader(engine, name) for name in ("alice", "alice", "bob"))
    try:
        assert await alice.lead()
        assert await bob.lead()
        assert not await duplicate.lead()
        await alice.let_go()
        assert await duplicate.lead()
        assert await bob.lead()
    finally:
        for leader in (duplicate, alice, bob):
            await leader.let_go()
        await engine.dispose()


async def test_a_factory_with_an_empty_queue_preserves_peer_decisions(
    uow: UnitOfWork, ids: list[str]
) -> None:
    alice, bob = QueueService(uow, "alice"), QueueService(uow, "bob")
    for installation, queue, cards in (("alice", alice, ids), ("bob", bob, [])):
        ports = Fakes(cards)
        service = FollowerService(
            uow,
            FollowerPorts(board=ports, work=ports, filing=ports),
            queue,
            factory_id=installation,
        )
        await service.run_pass(("start_queued",))
    assert await alice.plan() == {ids[0]: "", ids[1]: "sample 1 of 1"}
    assert await bob.plan() == {}


async def test_two_installs_dispatch_from_fresh_capacity_in_serial_order(
    settings: Settings,
    migrated: None,  # noqa: ARG001
) -> None:
    engine = create_engine(settings)
    uow = UnitOfWork(create_session_factory(engine))
    started: list[str] = []

    class SharedCapacity(Fakes):
        @override
        async def active(self) -> list[ActiveRunFact]:
            occupied = list(started)
            await asyncio.sleep(0.05)
            return [
                ActiveRunFact(repository="sample", ticket_id=ticket, stage="build", active=True)
                for ticket in occupied
            ]

        @override
        async def start(
            self,
            ticket_id: str,
            stage: str,
            repair: Repair | None = None,
            *,
            expected_head: str = "",
            retry_run: str = "",
        ) -> None:
            await super().start(
                ticket_id, stage, repair, expected_head=expected_head, retry_run=retry_run
            )
            started.append(ticket_id)

    numbers: list[int] = []
    try:
        async with uow() as session:
            numbers = list(
                (
                    await session.execute(
                        text(
                            "insert into tickets(repository,title) "
                            "values ('sample','A'),('sample','B') returning number"
                        )
                    )
                ).scalars()
            )
        services = []
        for name, number in zip(("alice", "bob"), numbers, strict=True):
            ports = SharedCapacity([f"CF-{number}"])
            services.append(
                FollowerService(
                    uow,
                    FollowerPorts(work=ports, board=ports, filing=ports),
                    QueueService(uow, name),
                    factory_id=name,
                )
            )
        await asyncio.gather(*(service.run_pass(("start_queued",)) for service in services))
        assert len(started) == 1
    finally:
        if numbers:
            async with uow() as session:
                await session.execute(
                    text("delete from tickets where number = any(:numbers)"),
                    {"numbers": list(numbers)},
                )
        await engine.dispose()


async def test_timeout_reports_which_step_failed_and_continues(
    follower: FollowerService, fakes: Fakes
) -> None:
    fakes.observe = AsyncMock(side_effect=TimeoutError())
    report = await follower.run_pass(("observe", "file_recurring"))
    assert "observe timed out" in report.steps["observe"]
    assert report.steps["file_recurring"] == "0 filed"


async def test_slow_start_allows_maintenance_and_losing_leadership_cancels_it(
    follower: FollowerService, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    attempts = 0

    async def waiting(*_args: object, **_kwargs: object) -> None:
        nonlocal attempts
        attempts += 1
        entered.set()
        follower.wake()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    keep = AsyncMock(return_value=0)
    monkeypatch.setattr(fakes, "start", waiting)
    monkeypatch.setattr(fakes, "keep", keep)
    calls = 0

    async def lead() -> bool:
        nonlocal calls
        calls += 1
        if calls > 3:
            raise asyncio.CancelledError
        follower.wake()
        return calls < 3

    with pytest.raises(asyncio.CancelledError):
        await follower.run(2, lead)
    assert attempts == 1
    assert entered.is_set()
    assert cancelled.is_set()
    assert keep.await_count == 2


async def test_one_launch_os_error_does_not_starve_the_next_ticket(
    follower: FollowerService,
    fakes: Fakes,
    ids: list[str],
    uow: UnitOfWork,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = AsyncMock(side_effect=[FileNotFoundError("private path"), None])
    monkeypatch.setattr(fakes, "start", start)
    report = await follower.run_pass(("start_queued",))
    assert report.steps["start_queued"] == "1 started of 2 planned"
    notes = await QueueService(uow).owner_actions()
    assert "FileNotFoundError" in notes[ids[0]]
    assert "private path" not in notes[ids[0]]
    assert start.await_args_list[-1].args[0] == ids[1]


async def test_unexpected_dispatch_error_does_not_end_polling(
    follower: FollowerService, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    cards = fakes.cards
    attempts = 0

    async def transient() -> list[Card]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ValueError("bad snapshot")
        return await cards()

    monkeypatch.setattr(fakes, "cards", transient)

    async def lead() -> bool:
        if fakes.started:
            raise asyncio.CancelledError
        follower.wake()
        await asyncio.sleep(0.01)
        return True

    reports: list[tuple[str, ...]] = []
    async with asyncio.timeout(5):
        with pytest.raises(asyncio.CancelledError):
            await follower.run(2, lead, report=reports.append)
    assert ("start_queued", "ValueError") in reports
    assert fakes.started == [(fakes.ids[0], "build")]


async def test_maintenance_success_does_not_clear_failed_dispatch(
    follower: FollowerService, monkeypatch: pytest.MonkeyPatch
) -> None:

    reports: list[tuple[str, ...]] = []
    success = PassReport(steps={})
    failed = PassReport(steps={}, failed_steps=("start_queued",))
    monkeypatch.setattr(follower, "run_pass", AsyncMock(side_effect=[failed, success, success]))
    for step in ("start_queued", "collect", "start_queued"):
        await follower._pass((step,), reports.append)
    assert reports == [("start_queued",), ("start_queued",), ()]


async def test_repeated_queue_hold_emits_one_startup_event_per_ticket(
    uow: UnitOfWork, fakes: Fakes
) -> None:
    observed = Mock()
    follower = FollowerService(
        uow,
        FollowerPorts(board=fakes, work=fakes, filing=fakes),
        QueueService(uow),
        preflight=AsyncMock(return_value="Missing tools"),
        on_hold=observed,
    )
    await follower.run_pass(("start_queued",))
    await follower.run_pass(("start_queued",))
    assert observed.call_count == len(fakes.ids)
    assert observed.call_args.args[0].reason == "Missing tools"


@pytest.mark.parametrize("error", [CheckoutBlockedError, SetupFailedError])
async def test_setup_retries_back_off_without_holding_another_ticket(
    fakes: Fakes, uow: UnitOfWork, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    now = NOW
    first, second = fakes.ids
    ports = FollowerPorts(board=fakes, work=fakes, filing=fakes)
    queue = QueueService(uow)
    observed = Mock()
    service = FollowerService(uow, ports, queue, clock=lambda: now, on_hold=observed)
    attempted: list[str] = []

    async def launch(ticket: str, stage: str, *_: object, **__: object) -> None:
        if ticket == first:
            attempted.append(stage)
            raise error("setup failed token=opaque")
        fakes.started.append((ticket, stage))

    monkeypatch.setattr(fakes, "start", launch)
    for minute in (0, 1, 3, 7, 15):
        now = NOW + timedelta(minutes=minute)
        await service.run_pass(("start_queued",))
        now += timedelta(seconds=10)
        await service.run_pass(("start_queued",))
    now += timedelta(days=1)
    await service.run_pass(("start_queued",))
    assert len(attempted) == 5
    assert fakes.started == [(second, "build")] * 11
    assert observed.call_count == 5
    reason = (await queue.owner_actions())[first]
    assert "setup failed" in reason
    assert "opaque" not in reason
    assert "start by hand" in reason
    assert "10:01:00 UTC" in observed.call_args_list[0].args[0].reason

    # A new stage or a manual run changes the attempt identity.
    fakes.run_stage[first] = "review"
    await service.run_pass(("start_queued",))
    assert attempted[-1] == "review"
    assert "start by hand" not in (await queue.owner_actions())[first]


async def test_new_run_or_leaving_the_queue_clears_a_setup_hold(
    follower: FollowerService, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = fakes.ids[0]
    cards = (await fakes.cards())[:1]
    monkeypatch.setattr(fakes, "cards", AsyncMock(return_value=cards))
    start = AsyncMock(
        side_effect=[SetupFailedError("setup"), None, CheckoutBlockedError("path"), None]
    )
    monkeypatch.setattr(fakes, "start", start)
    await follower.run_pass(("start_queued",))
    cards[0] = cards[0].model_copy(update={"last_end": NOW + timedelta(seconds=1)})
    await follower.run_pass(("start_queued",))
    await follower.run_pass(("start_queued",))
    cards.clear()
    await follower.run_pass(("start_queued",))
    cards.append(
        Card(id=first, repository="sample", stage="build", last_end=NOW + timedelta(seconds=1))
    )
    await follower.run_pass(("start_queued",))
    assert start.await_count == 4

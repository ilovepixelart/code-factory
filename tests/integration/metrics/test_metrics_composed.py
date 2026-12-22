"""The metrics of the composed app read the real runs and checks: rows the test writes show."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app_lifespan import IDLE_MODULES
from code_factory.app import build_services
from code_factory.checks.service import CheckService
from code_factory.follower.service import FollowerService
from code_factory.metrics.models import CheckRecord
from code_factory.metrics.module import ChecksAdapter, RunsAdapter
from code_factory.metrics.rules.flow import first_builds
from code_factory.metrics.service import MetricsService
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine
from code_factory.platform.errors import DatabaseUnavailableError
from code_factory.platform.module import Resources
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import SPAWN_FAILED_CODE
from code_factory.runs.repository import RunRepository
from code_factory.talk.service import TalkService
from code_factory.tickets.models import NewTicket, Ticket
from code_factory.tickets.service import ActivityService, TicketService
from code_factory.tickets.tables import TicketActivityRow
from git_support import git, make_repo
from metrics_support import pull_request
from record_sql import recorded
from runs_values import a_run
from ticket_values import NOW as TICKETS_NOW
from ticket_values import OWNER

COMMIT = "c" * 40


@pytest.fixture
def services(settings: Settings, uow: UnitOfWork) -> Services:
    resources = Resources(settings, create_engine(settings), uow, BackgroundTasks())
    return build_services(resources, IDLE_MODULES)


async def test_flow_reads_tickets_cuts_and_run_history_in_batches(
    services: Services, tickets: TicketService, connection: AsyncConnection, tmp_path: Path
) -> None:
    repositories = services.get(RepositoryService)
    metrics = services.get(MetricsService)

    async def track(name: str) -> None:
        await repositories.track(tmp_path / name)
        active = await tickets.create(NewTicket(repository=name, title="Active"), by=OWNER)
        await tickets.set_branch(active.id, "feature", by=OWNER)
        await tickets.create(NewTicket(repository=name, title="Untouched"), by=OWNER)

    await track("sample")
    with recorded(connection) as first:
        assert (await metrics.flow()).in_flight == 1
    for name in ("other", "second", "third"):
        await track(name)
    with recorded(connection) as more:
        page = await metrics.flow()
    assert page.in_flight == 4
    assert len(more) == len(first)
    assert sum("from runs " in sql.lower() for sql in more) == 1
    assert not any("tickets.description" in sql.lower() for sql in more)


async def test_the_flow_agents_table_counts_a_recorded_run_and_its_cost(
    services: Services, db_session: AsyncSession, ticket: Ticket
) -> None:
    started = datetime.now(UTC) - timedelta(hours=1)
    await RunRepository(db_session).insert(
        a_run(
            ticket.number, agent="writer", model="m-1", started_at=started, exit_code=0,
            ended_at=started + timedelta(minutes=5), tokens=1200, cost=0.5,
        )
    )  # fmt: skip

    page = await services.get(MetricsService).flow("7d")

    [row] = page.agents
    assert (row.agent, row.model, row.runs, row.finished, row.tokens, row.cost) == (
        "writer", "m-1", 1, 1, 1200, 0.5,
    )  # fmt: skip


async def test_the_build_starts_are_the_first_build_run_of_each_ticket(
    services: Services, db_session: AsyncSession, ticket: Ticket
) -> None:
    first = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    repo = RunRepository(db_session)
    await repo.insert(a_run(ticket.number, "run-1", started_at=first, exit_code=0))
    await repo.insert(a_run(ticket.number, "run-2", started_at=first + timedelta(hours=2)))
    await repo.insert(a_run(ticket.number, "run-3", stage="review", started_at=first, exit_code=0))

    runs = await RunsAdapter(services).since(first - timedelta(days=1))
    starts = first_builds(
        runs, ["sample"], first.timestamp(), (first + timedelta(days=1)).timestamp()
    )
    assert starts == {"sample": {ticket.id: first.timestamp()}}


async def test_a_checks_record_is_read_as_the_verdict_and_the_step_times(
    services: Services, tickets: TicketService, ticket: Ticket
) -> None:
    data: dict[str, object] = {
        "commit": COMMIT, "exit_code": 1, "seconds": {"lint": 3},
        "steps": {"lint": "passed", "tests": "failed"},
    }  # fmt: skip
    await tickets.record_activity(ticket.id, "checks", data, by="board")
    adapter = ChecksAdapter(services.get(CheckService))

    assert await adapter.records("sample", [ticket.id]) == [
        CheckRecord(ticket_id=ticket.id, commit=COMMIT, exit_code=1, at=TICKETS_NOW)
    ]
    assert await adapter.records("other", [ticket.id]) == []
    steps = {s.step: s.runs for s in await services.get(MetricsService).step_times()}
    assert steps == {"lint": 1, "tests": 1}


async def test_an_imported_repository_keeps_merges_whose_tickets_are_missing_from_the_board(
    services: Services,
    tickets: TicketService,
    ticket: Ticket,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    root = make_repo(tmp_path)
    await services.get(RepositoryService).track(root)
    now = datetime.now(UTC).timestamp()
    historical = pull_request(root, 1, "ticket/cf-900001", now - 7200)
    current_branch = f"ticket/{ticket.id.lower()}"
    current = pull_request(root, 2, current_branch, now - 3600)
    head = git(root, "rev-parse", current_branch)
    await tickets.record_activity(ticket.id, "checks", {"commit": head, "exit_code": 0}, by="board")

    [result] = await services.get(MetricsService).refresh("sample")

    assert (result.seen, result.inserted) == (2, 2)
    rows = await db_session.execute(
        text(
            "select commit, ticket_id, checks from metrics_merges "
            "where repository = 'sample' order by pull"
        )
    )
    assert rows.all() == [(historical, "CF-900001", "none"), (current, ticket.id, "passed")]


async def test_failure_filing_accepts_mixed_tracker_history(
    services: Services,
    tickets: TicketService,
    ticket: Ticket,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    root = make_repo(tmp_path)
    await services.get(RepositoryService).track(root)
    now = datetime.now(UTC).timestamp()
    branch = "factory/DEMO-42-search"
    await tickets.set_branch(ticket.id, branch, by="owner")
    pull_request(root, 1, "fix/TASK-123", now - 7200)
    pull_request(root, 2, branch, now - 3600)
    await services.get(MetricsService).refresh("sample")
    rows = await db_session.scalars(text("select ticket_id from metrics_merges order by pull"))
    assert list(rows) == [None, ticket.id]
    await db_session.execute(text("update metrics_merges set ticket_id='TASK-123' where pull=1"))
    report = await services.get(FollowerService).run_pass(("file_failures",))
    assert report.failed_steps == (), report.steps


async def test_check_history_ignores_nonlocal_issue_refs_and_oversized_ticket_ids(
    services: Services, tickets: TicketService, ticket: Ticket
) -> None:
    await tickets.record_activity(
        ticket.id, "checks", {"commit": COMMIT, "exit_code": 0}, by="board"
    )
    adapter = ChecksAdapter(services.get(CheckService))
    imported = ["TRACKER-12", "CF-0", "CF-9223372036854775808", "CF-900001"]

    assert await adapter.records("sample", [*imported, ticket.id]) == [
        CheckRecord(ticket_id=ticket.id, commit=COMMIT, exit_code=0, at=TICKETS_NOW)
    ]
    assert await adapter.records("sample", imported) == []
    assert await adapter.records("sample", imported[:-1]) == []


async def test_check_history_keeps_the_attempt_limit_before_filtering_fast_records(
    services: Services, db_session: AsyncSession, ticket: Ticket
) -> None:
    data = {"ticket_number": ticket.number, "at": TICKETS_NOW, "kind": "checks", "by": "board"}
    await db_session.execute(
        insert(TicketActivityRow),
        [
            data | {"data": {"commit": "a" * 40, "exit_code": 0}},
            *[data | {"data": {"scope": "fast", "exit_code": 0}} for _ in range(99)],
            data | {"data": {"commit": COMMIT, "exit_code": 1}},
        ],
    )
    adapter = ChecksAdapter(services.get(CheckService))

    assert await adapter.records("sample", [ticket.id]) == [
        CheckRecord(ticket_id=ticket.id, commit=COMMIT, exit_code=1, at=TICKETS_NOW)
    ]


async def test_unavailable_check_history_still_surfaces_its_database_error(
    services: Services, monkeypatch: pytest.MonkeyPatch, ticket: Ticket
) -> None:
    async def unavailable(*_args: object, **_kwargs: object) -> None:
        raise DatabaseUnavailableError("the test database is not reachable")

    monkeypatch.setattr(services.get(ActivityService), "recent_repository_records", unavailable)
    adapter = ChecksAdapter(services.get(CheckService))

    with pytest.raises(DatabaseUnavailableError, match="test database is not reachable"):
        await adapter.records("sample", [ticket.id])


@pytest.mark.parametrize(
    ("stage", "evidence", "expected"),
    [
        ("build", "commit", 1),
        ("spec", "document", 1),
        ("review", "review_submitted", 1),
        ("review", "document", 0),
        ("build", "none", 0),
        ("spec", "none", 0),
        ("build", "dirty", 0),
    ],
)
async def test_recoveries_require_stage_evidence_and_count_owner_input(  # noqa: PLR0913
    *,
    services: Services,
    db_session: AsyncSession,
    ticket: Ticket,
    uow: UnitOfWork,
    stage: str,
    evidence: str,
    expected: int,
) -> None:
    now = datetime.now(UTC)
    before = now - timedelta(days=10)
    start = now - timedelta(minutes=10)
    store = RunRepository(db_session)
    await store.insert(
        a_run(
            ticket.number,
            "111111111111",
            stage=stage,
            agent="first",
            started_at=before,
            ended_at=before,
            exit_code=1,
        )
    )
    await store.insert(
        a_run(
            ticket.number,
            "222222222222",
            stage=stage,
            agent="second",
            started_at=start,
            ended_at=now,
            settled_at=now,
            exit_code=0,
            commits=[COMMIT] if evidence in {"commit", "dirty"} else [],
            uncommitted=evidence == "dirty",
            tokens=1200,
            cost=0.25,
        )
    )
    await db_session.execute(
        insert(TicketActivityRow),
        [
            {
                "ticket_number": ticket.number,
                "at": start,
                "kind": "run.started",
                "by": "board",
                "data": {"run": "222222222222", "retry_of": "111111111111"},
            },
            {
                "ticket_number": ticket.number,
                "at": now,
                "kind": evidence,
                "by": "run:222222222222",
                "data": {"name": "spec", "version": 1, "verdict": "pass"},
            },
        ],
    )
    talk = TalkService(uow, clock=lambda: start + timedelta(seconds=30))
    await talk.add_comment(ticket.id, "Keep the original format", by="owner:test")
    report = await services.get(MetricsService).recoveries("7d")
    row = report.total
    assert row == report.by_agent["switched"] == report.by_stage[stage]
    assert (row.attempts, row.pending, row.recovered) == (1, 0, expected)
    assert len(report.recent_failures) == 1 - expected
    if evidence == "dirty":
        assert report.recent_failures[0].finding == "Changes left uncommitted"
    assert (row.timed, row.median_seconds, row.p95_seconds) == (1, 600, 600)
    assert (row.unsuccessful_runs, row.missing_evidence) == (0, 1 - expected)
    assert (row.owner_input, row.recovered_without_input) == (1, 0)
    assert (row.tokens, row.cost, row.cost_missing) == (1200, 0.25, 0)


async def test_recovery_ignores_unlinked_starts_and_foreign_actors(
    services: Services, db_session: AsyncSession, ticket: Ticket
) -> None:
    now = datetime.now(UTC)
    await db_session.execute(
        insert(TicketActivityRow),
        [
            {
                "ticket_number": ticket.number,
                "at": now,
                "kind": "run.started",
                "by": "owner",
                "data": {"run": "222222222222", "retry_of": "111111111111"},
            },
            {
                "ticket_number": ticket.number,
                "at": now,
                "kind": "run.started",
                "by": "board",
                "data": {"run": "222222222222"},
            },
        ],
    )
    assert await services.get(ActivityService).recovery_entries(now - timedelta(days=1), now) == {}
    report = await services.get(MetricsService).recoveries("7d")
    assert report.total.attempts == 0


@pytest.mark.parametrize(
    ("failure", "finding"),
    [
        ("exit", "Run exited with code 1"),
        ("halt", "Run halted"),
        ("start", "Agent failed to start"),
        ("limit", "Agent usage limit reached"),
        ("missing", "No exit recorded"),
    ],
)
async def test_linked_pending_and_failed_attempts_do_not_inflate_recovery(
    services: Services, db_session: AsyncSession, ticket: Ticket, failure: str, finding: str
) -> None:
    now = datetime.now(UTC) - timedelta(minutes=1)
    earlier = now - timedelta(hours=1)
    store = RunRepository(db_session)
    await store.insert(
        a_run(ticket.number, "aaaaaaaaaaaa", started_at=earlier, ended_at=earlier, exit_code=1)
    )
    await store.insert(
        a_run(
            ticket.number,
            "bbbbbbbbbbbb",
            started_at=now,
            ended_at=now,
            settled_at=now,
            exit_code={"missing": None, "start": SPAWN_FAILED_CODE}.get(failure, 1),
            halted="private reason" if failure in {"halt", "start"} else "",
            limited_until=now if failure == "limit" else None,
            commits=[COMMIT],
        )
    )
    await store.insert(
        a_run(
            ticket.number,
            "cccccccccccc",
            started_at=now,
            ended_at=now,
            exit_code=0,
            factory_id="remote",
        )
    )
    links = [
        ("bbbbbbbbbbbb", "aaaaaaaaaaaa"),
        ("bbbbbbbbbbbb", "aaaaaaaaaaaa"),
        ("cccccccccccc", "bbbbbbbbbbbb"),
        ("dddddddddddd", "aaaaaaaaaaaa"),
    ]
    await db_session.execute(
        insert(TicketActivityRow),
        [
            {
                "ticket_number": ticket.number,
                "at": now,
                "kind": "run.started",
                "by": "board",
                "data": {"run": run, "retry_of": prior},
            }
            for run, prior in links
        ],
    )
    report = await services.get(MetricsService).recoveries()
    assert report.by_agent["same"].attempts == 1
    assert report.by_agent["remote"].pending == 1
    assert report.total.recovered == 0
    assert report.total.cost_missing == 2
    assert report.total.median_gap_seconds == 1800
    assert report.by_agent["remote"].median_gap_seconds == 0
    (incident,) = report.recent_failures
    assert (incident.ticket, incident.stage, incident.gap_seconds) == (ticket.id, "build", 3600)
    assert (incident.previous_run, incident.run) == ("aaaaaaaaaaaa", "bbbbbbbbbbbb")
    assert incident.finding == finding
    assert report.total.unsuccessful_runs == 1
    assert report.total.missing_evidence == 0
    assert report.total.timed == 1
    assert report.total.median_seconds == 0
    assert report.by_agent["remote"].p95_seconds is None

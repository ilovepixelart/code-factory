"""The factory measures the board's own runs, costs and pull requests through the real services."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.delivery.models import DeliveryEvent, PullReading
from code_factory.delivery.repository import DeliveryRepository
from code_factory.evals.models import Answer, AnswerRow
from code_factory.evals.service import JudgeService
from code_factory.factory.service import FactoryService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import Run
from code_factory.runs.repository import RunRepository
from code_factory.settings.service import SettingsService
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from record_sql import recorded

URL = "https://github.com/o/r/pull/12"


async def test_dashboard_scorers_batch_roots_and_counts_without_fetching_evidence(
    app: FastAPI, connection: AsyncConnection, tmp_path: Path
) -> None:
    services = app.state.services
    judge = services.get(JudgeService)
    settings = services.get(SettingsService)
    start = datetime(2026, 11, 1, tzinfo=UTC)
    end = start + timedelta(days=7)
    config = '[[scorers]]\nname = "tested"\nquestion = "Tested?"\n'
    for name in ("first", "second", "third"):
        root = tmp_path / name
        await services.get(RepositoryService).track(root)
        await settings.save_project(root, config, 0)
    for name, answer, at in (
        ("first", Answer.YES, start),
        ("first", Answer.NO, end),
        ("second", Answer.NO, start),
        ("second", Answer.UNCLEAR, start),
        ("second", Answer.YES, start - timedelta(seconds=1)),
        ("untracked", Answer.YES, start),
    ):
        row = AnswerRow(session_id=name, scorer="tested", answer=answer, evidence="reason", at=at)
        await judge.record_answer(name, row)

    with recorded(connection) as sql:
        results = await judge.scorer_counts(start, end)
    assert [(name, c.yes, c.no, c.unclear) for name, _, c in results] == [
        ("first", 1, 0, 0),
        ("second", 0, 1, 1),
        ("third", 0, 0, 0),
    ]
    assert sum("from project_settings" in q.lower() for q in sql) == 1
    assert sum("from eval_judgements" in q.lower() for q in sql) == 1
    assert not any("eval_judgements.evidence" in q.lower() for q in sql)
    await settings.save_project(tmp_path / "first", "", 1)
    assert [r for r, _, _ in await judge.scorer_counts(start, end)] == ["second", "third"]


async def test_scorer_page_reads_counts_and_ranked_sources_once_without_ticket_bodies(
    app: FastAPI, connection: AsyncConnection, tmp_path: Path
) -> None:
    services = cast("Services", app.state.services)
    judge = services.get(JudgeService)
    tickets = services.get(TicketService)
    assert await judge.scorer_table() == []
    now = datetime.now(UTC)
    for name in ("first", "second", "third"):
        root = tmp_path / name
        await services.get(RepositoryService).track(root)
        await services.get(SettingsService).save_project(
            root, '[[scorers]]\nname = "tested"\nquestion = "Tested?"\n', 0
        )

    async def file(name: str, rank: int) -> str:
        new = NewTicket(
            repository=name, title="Check the build", source=f"scorer:tested@{rank}", rank=rank
        )
        return (await tickets.create(new, by="owner")).id

    await tickets.archive(await file("first", 1), by="owner")
    await tickets.set_merged(await file("first", 2), True, by="owner")
    await file("first", 4)
    first = await file("first", 3)
    second = await file("second", 3)
    for name, age in (("first", 1), ("second", 14), ("third", 31)):
        row = AnswerRow(
            session_id=name,
            scorer="tested",
            answer=Answer.NO,
            evidence="reason",
            at=now - timedelta(days=age),
        )
        await judge.record_answer(name, row, log="large audit log")

    with recorded(connection) as sql:
        table = await judge.scorer_table()
    assert [(r.repository, r.week.no, r.month.no, r.ticket) for r in table] == [
        ("first", 1, 1, first),
        ("second", 0, 1, second),
        ("third", 0, 0, ""),
    ]
    assert sum("from tickets " in q.lower() for q in sql) == 1
    assert sum("from eval_judgements" in q.lower() for q in sql) == 1
    assert not any("tickets.description" in q or "eval_judgements.log" in q for q in sql)


async def test_a_costed_build_run_on_a_merged_pull_request_is_measured(
    app: FastAPI, uow: UnitOfWork
) -> None:
    services = app.state.services
    now = datetime.now(UTC)
    ticket = await services.get(TicketService).create(
        NewTicket(repository="sample", title="Audit log"), by="owner"
    )
    run = Run(
        id="r-measured", ticket_id=ticket.number, ticket_key=ticket.id, repository="sample",
        stage="build",
        started_at=now - timedelta(hours=2), ended_at=now - timedelta(hours=1), exit_code=0,
        cost=1.25, tokens=4000, agent="builder", model="opus",
    )  # fmt: skip
    async with uow() as session:
        await RunRepository(session).insert(run)
        delivery = DeliveryRepository(session)
        await delivery.record_pull(
            ticket.id, "sample", URL, PullReading(state="merged", ci="passed"), now
        )
        for kind, ago in (("pull_request", 50), ("merged_pull_request", 10)):
            await delivery.record(
                DeliveryEvent(
                    ticket_id=ticket.id, kind=kind, url=URL, at=now - timedelta(minutes=ago)
                )
            )

    board = await services.get(FactoryService).dashboard(
        (now - timedelta(days=7)).timestamp(), now.timestamp()
    )

    assert board.prs.model_dump()["merged"] == 1
    assert (board.cost.priced, board.cost.of, board.cost.median) == (1, 1, 1.25)
    assert {c.component: c.total for c in board.cost.by_component}["build"] == 1.25
    assert board.expensive[0].url == URL

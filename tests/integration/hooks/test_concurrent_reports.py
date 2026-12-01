"""Repeat reports arriving on independent database connections."""

import asyncio

import pytest

from code_factory.hooks.service.neighbours import TicketsAdapter
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine, create_session_factory
from code_factory.platform.services import Services
from code_factory.tickets.service import ActivityService, TicketService
from hooks_fakes import NOW, Fakes


async def test_each_concurrent_repeat_gets_its_own_count(
    settings: Settings,
    serve_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(
        settings.model_copy(update={"db_schema": serve_env["CODE_FACTORY_DB_SCHEMA"]})
    )
    try:
        uow = UnitOfWork(create_session_factory(engine))
        services = Services()
        services.add(ActivityService, ActivityService(uow))
        services.add(TicketService, TicketService(uow))
        fakes = Fakes()
        monkeypatch.setattr(fakes, "tickets", TicketsAdapter(services))
        hooks = fakes.service()
        report = {"fingerprint": "checkout"}
        reports = await asyncio.gather(
            *(hooks.report_error("sample", report, NOW) for _ in range(6))
        )
        (first,) = [receipt for receipt in reports if receipt.created]
        assert first.count == 1
        assert {r.ticket_id for r in reports} == {first.ticket_id}
        assert sorted(r.count for r in reports) == list(range(1, 7))
        history = await services.get(ActivityService).list_activity(
            first.ticket_id, kinds=["reported"]
        )
        assert len(history.items) == len(reports) - 1
    finally:
        await engine.dispose()

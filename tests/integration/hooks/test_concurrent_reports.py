"""Repeat reports arriving on independent database connections."""

import asyncio
from uuid import uuid4

import pytest

from code_factory.hooks.service.neighbours import TicketsAdapter
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine, create_session_factory
from code_factory.platform.services import Services
from code_factory.tickets.service import ActivityService, TicketService
from hooks_fakes import NOW, Fakes


@pytest.mark.usefixtures("migrated")
async def test_each_concurrent_repeat_gets_its_own_count(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(settings)
    try:
        uow = UnitOfWork(create_session_factory(engine))
        services = Services()
        services.add(ActivityService, ActivityService(uow))
        services.add(TicketService, TicketService(uow))
        fakes = Fakes()
        monkeypatch.setattr(fakes, "tickets", TicketsAdapter(services))
        repository = f"reports-{uuid4().hex}"
        fakes.repositories.names.add(repository)
        hooks = fakes.service()
        report = {"fingerprint": "checkout"}
        first = await hooks.report_error(repository, report, NOW)
        repeats = await asyncio.gather(
            *(hooks.report_error(repository, report, NOW) for _ in range(6))
        )
        assert {r.ticket_id for r in repeats} == {first.ticket_id}
        assert sorted(r.count for r in repeats) == list(range(2, 8))
        history = await services.get(ActivityService).list_activity(
            first.ticket_id, kinds=["reported"]
        )
        assert len(history.items) == len(repeats)
    finally:
        await engine.dispose()

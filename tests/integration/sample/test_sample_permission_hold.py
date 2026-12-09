"""The demo's waiting permission request: held on the demo's repair run, and only on a sample."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app_lifespan import IDLE_MODULES
from code_factory.app import build_services
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine
from code_factory.platform.module import Resources
from code_factory.runs.models import PermissionRequest
from code_factory.runs.repository import PermissionRepository, RunRepository
from code_factory.runs.service import PermissionService
from code_factory.sample.module import module
from code_factory.sample.service.permissions import _answered, hold_request
from code_factory.tickets.models import Ticket
from runs_fakes import Fakes
from runs_values import a_run

# The run the demo's repair round names, and the first two commands it asks the owner about.
REPAIR_RUN = "demo-repair-1"
FIRST = "sh ops/rotate_keys.sh --dry-run"
SECOND = "gh run rerun --failed"
WAIT_S = 10


async def _waiting(permissions: PermissionService, *, after: str = "") -> PermissionRequest:
    async with asyncio.timeout(WAIT_S):
        while True:
            found = [r for r in await permissions.pending(datetime.now(UTC)) if r.id != after]
            if found:
                return found[0]
            await asyncio.sleep(0.01)


async def test_a_request_waits_on_the_repair_run_and_the_next_follows_the_answer(
    uow: UnitOfWork, db_session: AsyncSession, ticket: Ticket, tmp_path: Path
) -> None:
    await RunRepository(db_session).insert(a_run(ticket.number, REPAIR_RUN, worktree=str(tmp_path)))
    permissions = PermissionService(uow, Fakes(tmp_path).config, poll_s=30)

    holding = asyncio.create_task(hold_request(permissions, pause_s=0))
    try:
        first = await _waiting(permissions)
        await permissions.answer(first.id, allow=True, by="owner:owner")
        second = await _waiting(permissions, after=first.id)
    finally:
        holding.cancel()
        await asyncio.gather(holding, return_exceptions=True)

    assert (first.run_id, first.ticket_key, first.tool) == (REPAIR_RUN, ticket.id, "Bash")
    assert (first.summary, second.summary) == (FIRST, SECOND)
    # The served board stopped: its request no longer waits for an answer nobody can deliver.
    assert await permissions.pending(datetime.now(UTC)) == []


async def test_a_board_without_the_repair_run_is_asked_nothing(
    uow: UnitOfWork, tmp_path: Path
) -> None:
    permissions = PermissionService(uow, Fakes(tmp_path).config, poll_s=30)

    async with asyncio.timeout(WAIT_S):
        await hold_request(permissions, pause_s=0)

    assert await permissions.pending(datetime.now(UTC)) == []
    assert await permissions.answered_counts() == {}


@pytest.mark.parametrize(
    ("database", "schema", "started"),
    [
        (None, "demo", ["demo-permission-request"]),
        ("board", "demo", []),
        (None, "public", []),
    ],
)
async def test_the_request_is_held_only_on_a_sample_schema_of_a_test_database(
    settings: Settings, uow: UnitOfWork, database: str | None, schema: str, started: list[str]
) -> None:
    """`database` None keeps the suite's own `_test` database; a name replaces it in its URL."""
    url = make_url(settings.database_url.get_secret_value())
    named = url.set(database=database or url.database).render_as_string(hide_password=False)
    served = settings.model_copy(update={"database_url": SecretStr(named), "db_schema": schema})
    engine = create_engine(settings)
    tasks = BackgroundTasks()
    try:
        services = build_services(Resources(served, engine, uow, tasks), IDLE_MODULES)
        assert module.background is not None
        async with tasks.run():
            module.background(services, tasks)
            assert tasks.names == started
    finally:
        await engine.dispose()


async def test_demo_answers_only_its_own_request(
    uow: UnitOfWork, db_session: AsyncSession, ticket: Ticket, tmp_path: Path
) -> None:
    await RunRepository(db_session).insert(a_run(ticket.number, REPAIR_RUN, worktree=str(tmp_path)))
    permissions = PermissionService(uow, Fakes(tmp_path).config)
    older = PermissionRequest(
        id="abcdef000001",
        run_id=REPAIR_RUN,
        repository=ticket.repository,
        ticket_key=ticket.id,
        tool="Bash",
        summary=FIRST,
        requested_at=datetime.now(UTC),
    )
    await PermissionRepository(db_session).add_request(older)
    await _answered(permissions, REPAIR_RUN, FIRST, allow=True, by="demo")
    assert [row.id for row in await permissions.pending(datetime.now(UTC))] == [older.id]

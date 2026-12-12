"""Claim decisions queue up in the process, not on pooled connections: with a pool of two, a
decision whose own port reads need a second connection still finishes while others wait."""

import asyncio
from collections.abc import AsyncGenerator, Sequence

import pytest
from sqlalchemy import text

from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_session_factory
from code_factory.platform.db.engine import create_engine
from code_factory.platform.errors import ConflictError, DatabaseUnavailableError
from code_factory.team.models import TeamAgent
from code_factory.team.repository import LeaseRepository
from code_factory.team.service import TeamService
from team_fakes import FakeClock, Fakes
from team_values import agent


class AgentsReadingTheDatabase:
    """An agents port that, as the real one does, reads through the same pool."""

    def __init__(self, uow: UnitOfWork, agents: Sequence[TeamAgent]) -> None:
        self._uow = uow
        self._agents = list(agents)

    async def team_agents(self) -> list[TeamAgent]:
        async with self._uow() as session:
            await session.execute(text("select 1"))
        return list(self._agents)


@pytest.fixture
async def small_pool(
    settings: Settings,
    migrated: None,  # noqa: ARG001
) -> AsyncGenerator[tuple[UnitOfWork, list[int]]]:
    """A unit of work over a pool of two connections, and the committed tickets made through it."""
    # The app's engine over a pool of two, so it reads the worker's schema as the app does.
    engine = create_engine(
        settings.model_copy(
            update={"db_pool_size": 2, "db_max_overflow": 0, "db_pool_timeout_s": 3}
        )
    )
    uow = UnitOfWork(create_session_factory(engine))
    made: list[int] = []
    try:
        yield uow, made
    finally:
        async with uow() as session:
            await session.execute(
                text("delete from team_leases where ticket_number = any(:made)"), {"made": made}
            )
            await session.execute(
                text("delete from tickets where number = any(:made)"), {"made": made}
            )
        await engine.dispose()


async def test_concurrent_claims_do_not_use_up_the_pool_their_own_reads_need(
    small_pool: tuple[UnitOfWork, list[int]],
) -> None:
    uow, made = small_pool
    async with uow() as session:
        for _ in range(4):
            row = await session.execute(
                text(
                    "insert into tickets (repository, title) values ('pool', 'p') returning number"
                )
            )
            made.append(row.scalar_one())
    fakes = Fakes()
    fakes.agents = AgentsReadingTheDatabase(  # ty: ignore[invalid-assignment]
        uow, [agent(f"a{n}", "build") for n in range(4)]
    )
    team = TeamService(uow, fakes.ports, clock=FakeClock())
    async with asyncio.timeout(10):
        claims = await asyncio.gather(*(team.claim_for_run(f"CF-{n}", "build") for n in made))
    assert sorted(c.agent.name for c in claims if c.agent) == ["a0", "a1", "a2", "a3"]


async def test_concurrent_start_refusals_do_not_hold_a_connection_while_reading_ports(
    small_pool: tuple[UnitOfWork, list[int]],
) -> None:
    uow, made = small_pool
    async with uow() as session:
        for _ in range(4):
            row = await session.execute(
                text(
                    "insert into tickets (repository, title) values ('pool', 'p') returning number"
                )
            )
            made.append(row.scalar_one())
    fakes = Fakes()
    fakes.agents = AgentsReadingTheDatabase(  # ty: ignore[invalid-assignment]
        uow, [agent(f"a{n}", "build") for n in range(4)]
    )
    team = TeamService(uow, fakes.ports, clock=FakeClock())
    async with asyncio.timeout(10):
        refusals = await asyncio.gather(*(team.start_refusal(f"CF-{n}", "build") for n in made))
    assert refusals == [None, None, None, None]


async def _claim_for_disconnect(
    small_pool: tuple[UnitOfWork, list[int]],
) -> tuple[TeamService, TeamService, int, int]:
    uow, made = small_pool
    async with uow() as session:
        row = await session.execute(
            text("insert into tickets (repository, title) values ('pool', 'p') returning number")
        )
        number = int(row.scalar_one())
        made.append(number)
    fakes = Fakes()
    team = TeamService(uow, fakes.ports, clock=FakeClock(), factory_id="alice")
    peer = TeamService(uow, fakes.ports, clock=FakeClock(), factory_id="bob")
    claim = await team.claim_for_run(f"CF-{number}", "build")
    assert claim.lease_id is not None
    return team, peer, number, claim.lease_id


@pytest.mark.parametrize("next_statement", [False, True], ids=["commit", "read"])
async def test_disconnect_after_attach_rolls_back_and_releases_the_claim_lock(
    small_pool: tuple[UnitOfWork, list[int]], *, next_statement: bool
) -> None:
    uow, _ = small_pool
    team, peer, number, lease_id = await _claim_for_disconnect(small_pool)
    ticket = f"CF-{number}"
    terminated = False

    async def interrupted_attach() -> None:
        nonlocal terminated
        async with uow() as session:
            repo = LeaseRepository(session, "alice")
            await repo.lock()
            assert await repo.attach(number, "interrupted", expected=lease_id)
            pid = await session.scalar(text("select pg_backend_pid()"))
            async with uow() as control:
                assert await control.scalar(
                    text("select pg_terminate_backend(:pid, 5000)"), {"pid": pid}
                )
            terminated = True
            if next_statement:
                await repo.id_for(number)

    async with asyncio.timeout(15):
        with pytest.raises(DatabaseUnavailableError):
            await interrupted_attach()
        assert terminated
        assert [v.runs for v in await team.list_claims() if v.ticket_id == ticket] == [()]
        with pytest.raises(ConflictError, match="holds this ticket"):
            await peer.claim_for_run(ticket, "build")
        await team.attach_run(ticket, "retry", lease_id=lease_id)
        assert [v.runs for v in await peer.list_claims() if v.ticket_id == ticket] == [("retry",)]


async def test_retry_after_committed_attach_replaces_dead_connection_without_duplicate(
    small_pool: tuple[UnitOfWork, list[int]],
) -> None:
    uow, _ = small_pool
    team, peer, number, lease_id = await _claim_for_disconnect(small_pool)
    ticket = f"CF-{number}"
    # Hold one pool slot so the retry must check out the disconnected slot.
    async with asyncio.timeout(15), uow() as control:
        await control.execute(text("select 1"))
        async with uow() as session:
            repo = LeaseRepository(session, "alice")
            await repo.lock()
            assert await repo.attach(number, "committed", expected=lease_id)
            pid = await session.scalar(text("select pg_backend_pid()"))
        assert [v.runs for v in await peer.list_claims() if v.ticket_id == ticket] == [
            ("committed",)
        ]
        assert await control.scalar(text("select pg_terminate_backend(:pid, 5000)"), {"pid": pid})
        await team.attach_run(ticket, "committed", lease_id=lease_id)
        async with uow() as recovered:
            assert await recovered.scalar(text("select pg_backend_pid()")) != pid
    assert [v.runs for v in await peer.list_claims() if v.ticket_id == ticket] == [("committed",)]


async def test_disconnect_while_waiting_for_the_lock_preserves_the_original_claim(
    small_pool: tuple[UnitOfWork, list[int]],
) -> None:
    uow, _ = small_pool
    team, peer, number, lease_id = await _claim_for_disconnect(small_pool)
    ticket = f"CF-{number}"
    async with asyncio.timeout(15), uow() as control:
        await LeaseRepository(control, "bob").lock()

        async def interrupt_waiter(pid: int) -> None:
            blocked = text("select pg_backend_pid() = any(pg_blocking_pids(:pid))")
            # Only PostgreSQL can confirm the query is waiting on this exact backend.
            while not await control.scalar(blocked, {"pid": pid}):  # noqa: ASYNC110
                await asyncio.sleep(0.01)
            assert await control.scalar(
                text("select pg_terminate_backend(:pid, 5000)"), {"pid": pid}
            )

        async with asyncio.TaskGroup() as group:

            async def wait_for_lock() -> None:
                async with uow() as session:
                    pid = await session.scalar(text("select pg_backend_pid()"))
                    assert isinstance(pid, int)
                    group.create_task(interrupt_waiter(pid))
                    await LeaseRepository(session, "alice").lock()

            with pytest.raises(DatabaseUnavailableError):
                await wait_for_lock()

    assert await team.beat_start(ticket, lease_id)
    with pytest.raises(ConflictError, match="holds this ticket"):
        await peer.claim_for_run(ticket, "build")

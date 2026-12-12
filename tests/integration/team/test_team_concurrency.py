"""Claim and pick under real concurrency: separate committed sessions, since the savepoint
fixture of the other tests runs everything on one connection and cannot show a race."""

import asyncio
import multiprocessing
import os
from collections.abc import AsyncGenerator, Awaitable, Callable

import pytest
from sqlalchemy import text

from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine, create_session_factory
from code_factory.platform.errors import ConflictError
from code_factory.team.models import Claim
from code_factory.team.repository import LeaseRepository
from code_factory.team.service import TeamService
from team_fakes import FakeClock, Fakes
from team_values import NOW, agent

Setup = tuple[TeamService, TeamService, Fakes, Callable[[int], Awaitable[list[str]]]]


@pytest.fixture
async def committed(
    settings: Settings,
    clock: FakeClock,
    migrated: None,  # noqa: ARG001
    request: pytest.FixtureRequest,
) -> AsyncGenerator[Setup]:
    """Two services over committed sessions, as two processes would be (each has its own in-process
    lock, so only the database lock orders them), and a factory of committed tickets."""
    engine = create_engine(settings)
    uow = UnitOfWork(create_session_factory(engine))
    fakes = Fakes()
    made: list[int] = []

    async def tickets(count: int) -> list[str]:
        async with uow() as session:
            for _ in range(count):
                row = await session.execute(
                    text(
                        "insert into tickets (repository, title) "
                        "values ('race', 'r') returning number"
                    )
                )
                made.append(row.scalar_one())
        return [f"CF-{number}" for number in made[-count:]]

    first_factory, second_factory = getattr(request, "param", ("", ""))
    try:
        yield (
            TeamService(uow, fakes.ports, clock=clock, factory_id=first_factory),
            TeamService(uow, fakes.ports, clock=clock, factory_id=second_factory),
            fakes,
            tickets,
        )
    finally:
        async with uow() as session:
            await session.execute(
                text("delete from team_leases where ticket_number = any(:made)"), {"made": made}
            )
            await session.execute(
                text("delete from tickets where number = any(:made)"), {"made": made}
            )
        await engine.dispose()


@pytest.mark.parametrize("committed", [("", ""), ("alice", "bob")], indirect=True)
async def test_two_simultaneous_claims_on_one_ticket_give_one_claim_and_one_conflict(
    committed: Setup,
) -> None:
    team, rival, fakes, tickets = committed
    fakes.agents.agents = [agent("writer", "spec"), agent("scribe", "spec")]
    [ticket] = await tickets(1)
    results = await asyncio.gather(
        team.claim_for_run(ticket, "spec"),
        rival.claim_for_run(ticket, "spec"),
        return_exceptions=True,
    )
    claims = [r for r in results if isinstance(r, Claim)]
    refused = [r for r in results if isinstance(r, ConflictError)]
    assert (len(claims), len(refused)) == (1, 1)
    assert str(refused[0]) == "writer holds this ticket"
    assert [view.ticket_id for view in await team.list_claims() if view.ticket_id == ticket] == [
        ticket
    ]


async def test_two_tickets_and_one_free_agent_give_it_to_one_and_make_the_other_wait(
    committed: Setup,
) -> None:
    team, rival, fakes, tickets = committed
    fakes.agents.agents = [agent("writer", "spec")]
    first, second = await tickets(2)
    results = await asyncio.gather(
        team.claim_for_run(first, "spec"),
        rival.claim_for_run(second, "spec"),
        return_exceptions=True,
    )
    claims = [r for r in results if isinstance(r, Claim)]
    refused = [r for r in results if isinstance(r, ConflictError)]
    assert (len(claims), len(refused)) == (1, 1)
    assert str(refused[0]).startswith("writer working CF-")


async def test_two_tickets_and_two_agents_give_each_its_own_agent(committed: Setup) -> None:
    team, rival, fakes, tickets = committed
    fakes.agents.agents = [agent("writer", "spec"), agent("scribe", "spec")]
    first, second = await tickets(2)
    results = await asyncio.gather(
        team.claim_for_run(first, "spec"), rival.claim_for_run(second, "spec")
    )
    names = sorted(r.agent.name for r in results if r.agent is not None)
    assert names == ["scribe", "writer"]


@pytest.mark.parametrize("committed", [("alice", "bob")], indirect=True)
async def test_each_factory_can_dispatch_its_own_writer(committed: Setup) -> None:
    alice, bob, fakes, tickets = committed
    fakes.agents.agents = [agent("writer", "spec")]
    first, second = await tickets(2)
    claims = await asyncio.gather(
        alice.claim_for_run(first, "spec"), bob.claim_for_run(second, "spec")
    )
    assert [claim.agent.name for claim in claims if claim.agent] == ["writer", "writer"]
    assert await alice.busy() == {"writer": first}
    assert await bob.busy() == {"writer": second}
    assert not await bob.release(first, "writer")


def _crash_during_heartbeat(settings: Settings, number: int) -> None:
    """Exit after the update is sent, bypassing transaction and engine cleanup."""

    async def crash() -> None:
        engine = create_engine(settings)
        async with UnitOfWork(create_session_factory(engine))() as session:
            repo = LeaseRepository(session, "alice")
            await repo.lock()
            await repo.beat([number], NOW + 55)
            os._exit(73)

    asyncio.run(crash())


@pytest.mark.parametrize("committed", [("alice", "bob"), ("alice", "alice")], indirect=True)
async def test_crashed_heartbeat_rolls_back_and_late_starter_cannot_change_replacement(
    committed: Setup, settings: Settings, clock: FakeClock
) -> None:
    first, successor, _, tickets = committed
    [ticket] = await tickets(1)
    original = await first.claim_for_run(ticket, "spec")
    assert original.lease_id is not None
    worker = multiprocessing.get_context("spawn").Process(
        target=_crash_during_heartbeat, args=(settings, int(ticket.removeprefix("CF-")))
    )
    worker.start()
    try:
        await asyncio.to_thread(worker.join, 20)
        assert worker.exitcode == 73
    finally:
        if worker.is_alive():
            worker.kill()
            await asyncio.to_thread(worker.join)
        worker.close()

    async with asyncio.timeout(10):
        clock.now = NOW + 59
        with pytest.raises(ConflictError, match="holds this ticket"):
            await successor.claim_for_run(ticket, "spec")
        clock.now = NOW + 60
        replacement = await successor.claim_for_run(ticket, "spec")
        assert replacement.lease_id != original.lease_id
        assert not await first.beat_start(ticket, original.lease_id)
        with pytest.raises(ConflictError, match="claim changed"):
            await first.attach_run(ticket, "late", lease_id=original.lease_id)
        with pytest.raises(ConflictError, match="claim changed"):
            await first.end_claim(ticket, lease_id=original.lease_id)
        await successor.attach_run(ticket, "new", lease_id=replacement.lease_id)
        assert [v.runs for v in await successor.list_claims() if v.ticket_id == ticket] == [
            ("new",)
        ]

"""An archive is atomic with work admission and preserves history."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.checks.models import RunState
from code_factory.checks.repository.runs import RunStore
from code_factory.platform.errors import ConflictError
from code_factory.runs.repository import RunRepository
from code_factory.team.repository import LeaseRepository
from code_factory.tickets.models import Ticket
from code_factory.tickets.service import TicketService
from runs_values import a_run


async def test_archive_does_not_strand_active_run(
    ticket: Ticket, tickets: TicketService, db_session: AsyncSession
) -> None:
    await RunRepository(db_session).insert(a_run(ticket.number))
    with pytest.raises(ConflictError, match="stop it first"):
        await tickets.archive(ticket.id, by="owner")
    assert not (await tickets.get(ticket.id)).archived


async def test_archive_releases_claim_and_cancels_checks_until_restored(
    ticket: Ticket, tickets: TicketService, db_session: AsyncSession
) -> None:
    leases = LeaseRepository(db_session)
    checks = RunStore(db_session)
    now = datetime.now(UTC)
    await leases.add(ticket.number, "writer", now.timestamp())
    values = {
        "repository": ticket.repository,
        "subject": ticket.id,
        "scope": "fast",
        "commit": "abc",
        "state": "queued",
        "contained": "none",
        "owner": "local",
        "requested_by": "owner",
        "queued_at": now,
        "beat_at": now,
    }
    check = await checks.insert(values)
    assert check is not None
    await tickets.archive(ticket.id, by="owner")
    assert await leases.id_for(ticket.number) is None
    lost = await checks.get(check.id)
    assert lost is not None
    assert lost.state == RunState.LOST
    timestamp = now.timestamp()
    runs = RunRepository(db_session)
    candidate = a_run(ticket.number)
    with pytest.raises(ConflictError, match="archived"):
        await checks.insert(values)
    with pytest.raises(ConflictError, match="archived"):
        await leases.add(ticket.number, "writer", timestamp)
    with pytest.raises(ConflictError, match="archived"):
        await runs.insert(candidate)
    await tickets.unarchive(ticket.id, by="owner")
    assert await checks.insert(values) is not None

"""The Git adapter selects a branch using the real ticket graph."""

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.app import _GitTickets
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import NotFoundError
from code_factory.platform.services import Services
from code_factory.tickets.models import PullRequest, PullRequestState
from code_factory.tickets.repository import TicketRepository
from code_factory.tickets.rules import ticket_id
from code_factory.tickets.service import TicketService


@pytest.mark.parametrize("width", [1, 12])
async def test_stack_lookup_reads_each_depth_once(
    uow: UnitOfWork, tickets: TicketService, connection: AsyncConnection, width: int
) -> None:
    services = Services()
    services.add(TicketService, tickets)
    adapter = _GitTickets(services)
    async with uow() as session:
        repo = TicketRepository(session)
        child = await repo.insert({"repository": "sample", "title": "child"})
        parent = await repo.insert({"repository": "sample", "title": "parent", "branch": "topic"})
        closed = []
        for index in range(width):
            blocker = await repo.insert({"repository": "sample", "title": str(index)})
            await repo.put_pull_request(
                blocker.number,
                PullRequest(number=index + 1, state=PullRequestState.MERGED),
                blocker.created_at,
            )
            closed.append(blocker.number)
        await repo.replace_links(child.number, "blocked_by", [*closed, parent.number])
        await repo.replace_links(parent.number, "blocked_by", closed)

    reads = []

    def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if statement.lstrip().startswith("SELECT"):
            reads.append(statement)

    event.listen(connection.sync_connection, "before_cursor_execute", record)
    try:
        branch = await adapter.stack_parent("sample", ticket_id(child.number))
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", record)
    assert branch == "topic"
    assert len(reads) <= 3


@pytest.mark.parametrize(
    ("owner", "branch", "waiting", "second", "expected"),
    [
        ("sample", "topic", False, False, "topic"),
        ("another", "topic", False, False, None),
        ("sample", "", False, False, None),
        ("sample", "topic", True, False, None),
        ("sample", "topic", False, True, None),
    ],
)
async def test_stack_requires_one_local_branched_parent_with_no_open_blockers(  # noqa: PLR0913
    *,
    uow: UnitOfWork,
    tickets: TicketService,
    owner: str,
    branch: str,
    waiting: bool,
    second: bool,
    expected: str | None,
) -> None:
    async with uow() as session:
        repo = TicketRepository(session)
        child = await repo.insert({"repository": "sample", "title": "child"})
        parent = await repo.insert({"repository": owner, "title": "parent", "branch": branch})
        other = await repo.insert({"repository": "sample", "title": "other"})
        blockers = [parent.number, other.number] if second else [parent.number]
        await repo.replace_links(child.number, "blocked_by", blockers)
        if waiting:
            await repo.replace_links(parent.number, "blocked_by", [other.number])
    assert await tickets.stack_parent("sample", ticket_id(child.number)) == expected


async def test_stack_lookup_reports_unknown_foreign_and_trashed_tickets(
    uow: UnitOfWork, tickets: TicketService
) -> None:
    async with uow() as session:
        repo = TicketRepository(session)
        child = await repo.insert({"repository": "sample", "title": "child"})
        gone = await repo.insert({"repository": "sample", "title": "gone", "trashed": True})
        await repo.replace_links(child.number, "blocked_by", [gone.number])
    with pytest.raises(NotFoundError, match="does not exist"):
        await tickets.stack_parent("sample", ticket_id(gone.number))
    with pytest.raises(NotFoundError, match="no such ticket"):
        await tickets.stack_parent("another", ticket_id(child.number))
    with pytest.raises(NotFoundError, match=ticket_id(gone.number)):
        await tickets.stack_parent("sample", ticket_id(child.number))

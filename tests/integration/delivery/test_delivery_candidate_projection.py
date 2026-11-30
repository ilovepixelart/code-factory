"""Delivery receives the same candidate facts and order without hydrating the whole ticket list."""

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.delivery.ports import Candidate
from code_factory.delivery.service.neighbours import TicketsAdapter
from code_factory.platform.db import UnitOfWork
from code_factory.platform.services import Services
from code_factory.tickets.models import Column, PullRequest, PullRequestState
from code_factory.tickets.repository import TicketRepository
from code_factory.tickets.service import TicketService


async def test_delivery_candidates_preserve_board_order_and_visibility_in_one_query(
    uow: UnitOfWork, connection: AsyncConnection, tickets: TicketService
) -> None:
    services = Services()
    services.add(TicketService, tickets)
    adapter = TicketsAdapter(services)
    fixtures = (
        ("unranked early", 0, "one", "", {}),
        ("second rank", 2, "two", "open", {"repository": "another"}),
        ("first rank early", 1, "three", "closed", {"source": "issue:21"}),
        ("first rank late", 1, "four", "open", {}),
        ("unranked late", 0, "five", "", {}),
        ("archived", 1, "archived", "open", {"archived": True}),
        ("scratch", 1, "scratch", "open", {"scratch": True}),
        ("trashed", 1, "trashed", "open", {"trashed": True}),
        ("no branch", 1, "", "open", {}),
        ("merged by board", 1, "merged", "open", {"merged": True}),
        ("merged by host", 1, "upstream", "merged", {}),
    )
    async with uow() as session:
        repo = TicketRepository(session)
        for title, rank, branch, state, values in fixtures:
            row = await repo.insert(
                {"repository": "sample", "title": title, "rank": rank, "branch": branch} | values
            )
            if state:
                await repo.put_pull_request(
                    row.number,
                    PullRequest(number=row.number, state=PullRequestState(state)),
                    row.created_at,
                )

    expected = [
        Candidate.model_validate(ticket, from_attributes=True)
        for ticket in await tickets.list()
        if ticket.column in {Column.BUILD, Column.REVIEW} and ticket.branch
    ]
    statements: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if statement.lstrip().startswith("SELECT"):
            statements.append(statement)

    event.listen(connection.sync_connection, "before_cursor_execute", record)
    try:
        found = await adapter.candidates()
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", record)

    assert found == expected
    assert [candidate.title for candidate in found] == [
        "first rank early",
        "first rank late",
        "second rank",
        "unranked early",
        "unranked late",
    ]
    assert [candidate.column for candidate in found] == [
        "build",
        "review",
        "review",
        "build",
        "build",
    ]
    assert (found[0].source, found[2].repository) == ("issue:21", "another")
    assert len(statements) == 1
    assert "tickets.description" not in statements[0]

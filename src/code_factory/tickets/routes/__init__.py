"""The ticket routes: talk and review, and files (writes are the ticket-writes module's)."""

from fastapi import APIRouter

from code_factory.platform.errors import NotFoundError
from code_factory.tickets.routes import files, talk

router = APIRouter()
for part in (talk.router, files.router):
    router.include_router(part)


@router.get("/api/tickets/{ticket_id}", tags=["tickets"], summary="Resolve a short ticket link")
async def ticket_address(ticket_id: str, tickets: files.TicketsDep) -> dict[str, str]:
    """Look up a global Factory id, including tickets outside the open board."""
    repository = await tickets.repository_of(ticket_id)
    if repository is None:
        raise NotFoundError("No such ticket")
    return {"repository": repository}

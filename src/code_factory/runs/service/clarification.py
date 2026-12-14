"""Retrieve existing decisions before sending a run's question to the owner."""

from code_factory.memory.models import MemoryFilter
from code_factory.memory.service import MemoryService
from code_factory.platform.services import Services
from code_factory.platform.text import masked
from code_factory.talk.service import relevant
from code_factory.tickets.models import DocumentName
from code_factory.tickets.service import DocumentService, TicketService


async def context(services: Services, ticket: str, question: str) -> list[str]:
    """Use the ticket's repository, never a repository supplied by the agent."""
    tickets = services.get(TicketService)
    repository = await tickets.repository_of(ticket)
    if repository is None or repository == "":
        return []
    docs = await services.get(DocumentService).document_bodies(
        ticket, [DocumentName.SPEC, DocumentName.REQUIREMENTS]
    )
    entries = await services.get(MemoryService).list(
        MemoryFilter(repository=repository, status="active")
    )
    sources = [(name.value, body) for name, body in docs.items()]
    sources.extend((f"memory {e.id}", e.statement) for e in entries)
    return [masked(line) for line in relevant(question, sources)]

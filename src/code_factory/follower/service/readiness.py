"""Read document prerequisites for one queue pass in batches."""

from collections.abc import Awaitable, Callable, Mapping

from code_factory.follower.models import Card
from code_factory.runs.models import RunView
from code_factory.tickets.models import Ticket
from code_factory.tickets.service import DocumentService

type Readers = dict[str, tuple[bool, bool]]
type ReaderDue = Callable[[Ticket, list[RunView], Readers], Awaitable[str]]


async def prepare_documents(
    cards: list[Card],
    pending_docs: list[tuple[int, Ticket, bool]],
    history: Mapping[str, list[RunView]],
    documents: DocumentService,
    reader_due: ReaderDue,
) -> None:
    """Attach gaps and second-reader decisions in the original card order."""
    readers: Readers = {}
    gaps_by_id = await documents.build_gaps_for([ticket.id for _, ticket, _ in pending_docs])
    for index, ticket, pinned in pending_docs:
        gaps = gaps_by_id[ticket.id]
        card = cards[index]
        if pinned and not gaps:
            cards[index] = card.model_copy(
                update={"spec_pin_hold": "Spec is ready. Move the ticket to Build to continue."}
            )
        elif card.stage == "build" and not card.fix_due:
            reader = "" if gaps else await reader_due(ticket, history.get(ticket.id, []), readers)
            cards[index] = card.model_copy(update={"build_gaps": tuple(gaps), "run_stage": reader})

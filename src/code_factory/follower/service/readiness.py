"""Read document prerequisites for one queue pass in batches."""

from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime

from code_factory.follower.models import Card
from code_factory.follower.rules import ready
from code_factory.platform.errors import NotFoundError
from code_factory.platform.services import Services
from code_factory.runs.models import RunView, TicketLimits
from code_factory.runs.service import RunService
from code_factory.settings.models import ConfigUnjudgedError
from code_factory.talk.service import TalkService
from code_factory.tickets.models import Ticket
from code_factory.tickets.service import DocumentService

EMPTY_SPEC_LIMIT = 2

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


def _empty(run: RunView) -> bool:
    return (
        run.stage == "spec"
        and run.state == "finished"
        and run.ended_at is not None
        and run.commits == []
        and not run.uncommitted
    )


def empty_spec_since(views: list[RunView]) -> datetime | None:
    """Start of two consecutive empty Spec runs, newest first. Unknown Git evidence is not empty."""
    pair = views[:EMPTY_SPEC_LIMIT]
    if len(pair) < EMPTY_SPEC_LIMIT or not all(map(_empty, pair)):
        return None
    latest, previous = pair
    if previous.ended_at is None or previous.ended_at > latest.started_at:
        return None
    return previous.started_at


async def check_spec_progress(
    cards: list[Card],
    tickets: list[Ticket],
    history: Mapping[str, list[RunView]],
    services: Services,
) -> list[Card]:
    """Check non-Git evidence in batches only for tickets at risk of an empty retry loop."""
    candidates = {}
    for index, (card, ticket) in enumerate(zip(cards, tickets, strict=True)):
        if card.stage != "spec" or card.spec_pin_hold or not ready(card):
            continue
        views = history.get(card.id, [])
        if views and _empty(views[0]) and ticket.updated_at < views[0].started_at:
            candidates[card.id] = (index, ticket.updated_at, views)
    if not candidates:
        return cards
    ids = list(candidates)
    edits = await services.get(DocumentService).latest_edits(ids)
    inputs = await services.get(TalkService).latest_inputs(ids)
    for key, (index, updated, views) in candidates.items():
        changed = max(at for at in (updated, edits.get(key), inputs.get(key)) if at is not None)
        if changed >= views[0].started_at:
            continue
        since = empty_spec_since(views)
        stalled = since is not None and changed < since
        cards[index] = cards[index].model_copy(
            update={"spec_stalled": stalled, "retry_run": "" if stalled else views[0].id}
        )
    return cards


async def check_build_progress(
    cards: list[Card],
    tickets: list[Ticket],
    history: Mapping[str, list[RunView]],
    unchanged: set[str],
    services: Services,
) -> None:
    """Pause only automatic Build retries with unchanged evidence and no fresh input."""
    candidates = {
        card.id: (index, ticket.updated_at)
        for index, (card, ticket) in enumerate(zip(cards, tickets, strict=True))
        if card.id in unchanged
        and card.stage == "build"
        and card.retry_run
        and not card.run_stage
        and not card.repair
        and not card.intake_hold
        and ready(card)
    }
    if not candidates:
        return
    ids = list(candidates)
    edits = await services.get(DocumentService).latest_edits(ids)
    since = min(history[key][0].started_at for key in ids)
    inputs = await services.get(TalkService).owner_inputs(
        ids, since, datetime.max.replace(tzinfo=UTC)
    )
    for key, (index, updated) in candidates.items():
        latest = history[key][0]
        if any(at >= latest.started_at for at in inputs.get(key, [])):
            continue
        # Agent-authored work notes during the failed run are not new instructions.
        changed = max(updated, edits.get(key, updated))
        if latest.ended_at is not None and changed <= latest.ended_at:
            cards[index] = cards[index].model_copy(update={"build_stalled": True, "retry_run": ""})


async def _ticket_limits(runs: RunService, repository: str) -> TicketLimits:
    """Leave untracked or temporarily unreadable checkouts to the launch checks."""
    try:
        return await runs.ticket_limits(repository)
    except NotFoundError, ConfigUnjudgedError:
        return TicketLimits()


async def check_ticket_limits(
    cards: list[Card],
    tickets: list[Ticket],
    history: Mapping[str, list[RunView]],
    runs: RunService,
) -> None:
    """Reuse the queue's shared history and read settings once per eligible repository."""
    policies: dict[str, TicketLimits] = {}
    for index, (card, ticket) in enumerate(zip(cards, tickets, strict=True)):
        if not ready(card) or card.intake_hold or card.spec_stalled:
            continue
        repo = ticket.repository
        if repo not in policies:
            policies[repo] = await _ticket_limits(runs, repo)
        limits = policies[repo]
        if not limits.enabled:
            continue
        parallel = "1" if card.repair else ticket.parallel
        reason = runs.ticket_refusal(
            history.get(card.id, []), limits, card.run_stage or card.stage, parallel
        )
        if reason:
            cards[index] = card.model_copy(update={"budget_hold": reason})

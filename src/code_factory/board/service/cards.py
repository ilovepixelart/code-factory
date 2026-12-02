"""The cards of a read: each ticket's facts gathered in bulk, then the pure card rule."""

from typing import Any

from code_factory.board.models import CardFacts, PullFacts, RepositoryFacts, TicketRuns
from code_factory.board.rules.card import build_card
from code_factory.board.rules.parts import delivery_event, latest_check, queue_fields, session_chips
from code_factory.board.service.sources import BoardSources
from code_factory.board.service.world import World
from code_factory.platform.text import stamp
from code_factory.team.service import TeamService
from code_factory.tickets.models import Ticket

DEFAULT_BRANCH = "main"


def _own_pull(ticket: Ticket) -> PullFacts | None:
    pull = ticket.pull_request
    return None if pull is None else PullFacts(state=pull.state.value, url=pull.url)


async def card_facts(
    sources: BoardSources,
    world: World,
    tickets: list[Ticket],
) -> list[CardFacts]:
    """The facts of these tickets' cards: one bulk read per source."""
    ids = [t.id for t in tickets]
    asked = await sources.talk.open_counts(ids)
    runs = await sources.runs.card_runs(ids)
    pulls = await sources.delivery.pulls(ids)
    card_pulls = {t.id: pulls.get(t.id) or _own_pull(t) for t in tickets}
    heads = {
        ticket: (pull.head if pull else "")
        or (assessment.head if (assessment := world.placements.get(ticket)) else "")
        for ticket, pull in card_pulls.items()
    }
    checks = await sources.checks.latest_checks(heads)
    events = await sources.delivery.events(ids)
    holders = await sources.queue.holders(ids)
    relations = world.relations()
    sessions = session_chips(world.sessions, {t.id: t.branch for t in tickets}, DEFAULT_BRANCH)
    subagents: dict[str, list[dict[str, Any]]] = {}
    for agent in world.at_work:
        if agent.ticket in sessions:
            subagents.setdefault(agent.ticket, []).append(agent.model_dump())
    planned = {
        t.id: world.queue_plan[t.id]
        for t in tickets
        if t.id in world.queue_plan
        and (repo := world.repositories.get(t.repository))
        and repo.path
        and not runs.get(t.id, TicketRuns()).runs
    }
    ready = {t.repository for t in tickets if t.id in planned and not planned[t.id].note}
    changes = await sources.delivery.open_changes(ready) if ready else {}
    found = []
    for ticket in tickets:
        repository = world.repositories.get(ticket.repository) or RepositoryFacts(
            name=ticket.repository
        )
        pull = card_pulls[ticket.id]
        head = heads[ticket.id]
        ticket_runs = runs.get(ticket.id, TicketRuns())
        queue_note = planned.get(ticket.id)
        overlap = None
        if queue_note is not None and not queue_note.note:
            overlap = TeamService.overlap_note(
                f"{ticket.title} {ticket.description}",
                ticket.id,
                changes.get(ticket.repository, []),
            )
        found.append(
            CardFacts(
                ticket=ticket,
                placement=world.placement(ticket),
                head=head,
                stage_since=stamp(world.entered(ticket)),
                repository_path=repository.path,
                open_questions=asked.get(ticket.id, 0),
                open_blockers=relations.open_blockers(ticket),
                children=len(relations.children(ticket)),
                children_done=relations.children_done(ticket),
                pull=pull,
                check=latest_check(checks.get(ticket.id, []), head, pull),
                runs=ticket_runs,
                repository_budget=repository.budget_usd,
                sessions=sessions[ticket.id],
                subagents=subagents.get(ticket.id, []),
                delivery_history=events.get(ticket.id, []),
                delivery_event=delivery_event(events.get(ticket.id, []), pull, head),
                checks_configured=repository.checks_configured,
                queue=queue_fields(queue_note, holders.get(ticket.id), overlap),
            )
        )
    return found


async def build_cards(
    sources: BoardSources, world: World, tickets: list[Ticket]
) -> list[dict[str, Any]]:
    """The cards of these tickets."""
    return [build_card(facts, world.now) for facts in await card_facts(sources, world, tickets)]

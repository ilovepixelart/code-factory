"""Retire board-filed incidents after the default branch recovers."""

from code_factory.checks.service import CheckService
from code_factory.platform.services import Services
from code_factory.runs.service import RunService
from code_factory.tickets.models import TicketFilter
from code_factory.tickets.service import ActivityService, TicketService


async def retire_recovered(services: Services, repository: str) -> None:
    """Keep repair history while taking obsolete incidents out of dispatch."""
    checks = await services.get(CheckService).main_records()
    green = next((r for r in checks if r.repository == repository and not r.failed), None)
    if green is None:
        return
    tickets = services.get(TicketService)
    candidates = [
        t
        for t in await tickets.list(TicketFilter(repository=repository))
        if t.source.startswith("main:")
        and t.created_at <= green.at
        and not t.merged
        and t.pull_request is None
    ]
    if not candidates:
        return
    created = await services.get(ActivityService).records_of([t.id for t in candidates], "created")
    busy = {active.run.ticket_key for active in await services.get(RunService).active_runs()}
    for ticket in candidates:
        if ticket.id not in busy and any(
            event.by == "board" for event in created.get(ticket.id, [])
        ):
            await tickets.archive(ticket.id, by=f"board:main-passed:{green.commit}")

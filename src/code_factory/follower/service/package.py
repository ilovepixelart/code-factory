"""Optional ordering of automatic starts within a work package."""

import re
from collections.abc import Iterator

from code_factory.checks.service import CheckService
from code_factory.follower.service.queue_facts import QueueFacts
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.services import Services
from code_factory.tickets.models import Ticket


async def _ready(primary: Ticket, batch: QueueFacts, checks: CheckService) -> bool:
    if primary.id in batch.landed:
        return True
    facts = batch.assessed.get(primary.id)
    if (
        facts is None
        or facts.stage != "review"
        or facts.derived != "review"
        or not facts.head
        or facts.git_unreadable
        or not facts.facts_known
        or primary.id in batch.repairs
    ):
        return False
    try:
        return await checks.verdict(primary.repository, primary.id, facts.head) == "passed"
    except CodeFactoryError, OSError:
        return False


def _dependencies(ticket: Ticket) -> Iterator[tuple[str, set[str]]]:
    groups = {label for label in ticket.labels if re.fullmatch(r"group-[a-f0-9]{12}", label)}
    if not groups:
        return
    for label in ticket.labels:
        if re.fullmatch(r"wait-review-CF-[1-9]\d*", label, re.ASCII):
            yield label.removeprefix("wait-review-"), groups


async def package_holds(
    tickets: list[Ticket], batch: QueueFacts, services: Services
) -> dict[str, str]:
    """Only the current verified head of a matching package can release a dependent."""
    by_id = {ticket.id: ticket for ticket in tickets}
    ready: dict[str, bool] = {}
    holds = {}
    for ticket in tickets:
        for key, groups in _dependencies(ticket):
            primary = by_id.get(key)
            if primary is None or not groups.intersection(primary.labels) or key == ticket.id:
                holds[ticket.id] = f"Check the work package dependency on {key}"
                break
            if key not in ready:
                ready[key] = await _ready(primary, batch, services.get(CheckService))
            if not ready[key]:
                holds[ticket.id] = f"Waiting for {key} to reach Review with passing checks"
                break
    return holds

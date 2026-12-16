"""The `tickets` module as the platform sees it."""

from code_factory.factory.models import Observation
from code_factory.platform.mcp.scope import TicketRepositories
from code_factory.platform.module import Module, Resources
from code_factory.platform.services import Services
from code_factory.tickets import tables  # noqa: F401  # puts the tables on Base.metadata
from code_factory.tickets.models import NewActivity
from code_factory.tickets.routes import router
from code_factory.tickets.service import (
    ActivityService,
    CoordinatorService,
    DocumentService,
    QaHoldouts,
    ReviewService,
    TicketService,
)
from code_factory.tickets.tools import register_tools
from code_factory.undo.service import UndoService


def _provide(services: Services, resources: Resources) -> None:
    tickets = TicketService(resources.uow)
    services.add(TicketService, tickets)
    services.add(TicketRepositories, tickets)
    services.add(CoordinatorService, CoordinatorService(tickets, services.get(UndoService)))
    services.add(ActivityService, ActivityService(resources.uow))
    services.add(DocumentService, DocumentService(resources.uow))
    services.add(QaHoldouts, QaHoldouts(resources.settings.state_dir))
    services.add(ReviewService, ReviewService(resources.uow))


module = Module(name="tickets", provide=_provide, router=router, register_tools=register_tools)


class OwnerObservations:
    """Owner reports on delivery outcomes, in activity order with corrections last."""

    _kind = "delivery.observed"
    _author = "owner:factory"

    def __init__(self, activity: ActivityService) -> None:
        self._activity = activity

    async def record(self, ticket: str, observation: Observation) -> None:
        """Append a correction without rewriting earlier feedback."""
        await self._activity.append(
            ticket, NewActivity(kind=self._kind, data=observation.model_dump()), by=self._author
        )

    async def latest(self, tickets: list[str]) -> dict[tuple[str, str], Observation]:
        """Read the latest owner report per ticket and pull URL."""
        result = {}
        for ticket, records in (await self._activity.records_of(tickets, self._kind)).items():
            for record in records:
                if record.by == self._author:
                    entry = Observation.model_validate(record.data)
                    result[ticket, entry.pull_url] = entry
        return result

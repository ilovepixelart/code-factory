"""The flow port over the checks and stages services: what a run's end sets off."""

from code_factory.checks.service import CheckService
from code_factory.platform.errors import ConflictError
from code_factory.platform.services import Services
from code_factory.runs.models import Repair
from code_factory.stages.service import StageService
from code_factory.talk.service import TalkService
from code_factory.tickets.service import DocumentService, TicketService


class FlowAdapter:
    """The checks and stages steps a run's end sets off."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def format_build(self, repository: str, name: str, branch: str, base: str) -> None:
        """Apply configured formatting to the primary Build clone."""
        await self._services.get(CheckService).format_build(repository, name, branch, base)

    async def blueprint_guidance(self, ticket_id: str, stage: str, head: str) -> str:
        """Ask checks for the repository-approved workflow on this ticket."""
        return await self._services.get(CheckService).blueprint_guidance(ticket_id, stage, head)

    async def prepare_build(self, ticket_id: str) -> bool:
        """Seal the requested spec checks before creating an agent claim."""
        return await self._services.get(CheckService).prepare_build(ticket_id)

    async def verify_build(self, ticket_id: str, head: str) -> None:
        """Recheck the receipt against the commit the Build agent will receive."""
        await self._services.get(CheckService).verify_build(ticket_id, head)

    async def admit_repair(self, ticket_id: str, repair: Repair, run_id: str = "") -> None:
        """Refuse a duplicate or an exhausted round, reserving only an actual run."""
        stages = self._services.get(StageService)
        decision = await stages.begin_fix_round(
            ticket_id, repair.head, repair.reason, run_id=run_id, can_start=bool(run_id)
        )
        if decision.outcome == "halted":
            msg = f"Fix rounds exhausted ({decision.rounds}) on {repair.head[:12]}"
            raise ConflictError(msg)
        if decision.outcome == "given":
            msg = f"A {repair.reason} repair already ran on {repair.head[:12]}"
            raise ConflictError(msg)
        if (
            repair.reason == "ci"
            and decision.outcome == "waiting"
            and (hold := await stages.repeated_ci_hold(ticket_id, repair.head, decision.rounds))
        ):
            raise ConflictError(hold)

    async def release_repair(self, ticket_id: str, run_id: str) -> None:
        """Give back a reservation for which no process could launch."""
        await self._services.get(StageService).release_fix_round(ticket_id, run_id)

    async def spec_ended(self, ticket_id: str, branch: str) -> None:
        """Publish the fetched branch only after the requirements, plan and answers are ready."""
        if await self._services.get(DocumentService).build_gaps(ticket_id):
            return
        if (await self._services.get(TalkService).open_counts([ticket_id])).get(ticket_id, 0):
            return
        await self._services.get(TicketService).set_branch(
            ticket_id, branch, by="board", only_if_unset=True
        )

    async def asked_for_decision(self, ticket_id: str, run_id: str) -> bool:
        """Whether this run requested an owner decision before handing back its work."""
        return await self._services.get(TalkService).run_asked(ticket_id, run_id)

    async def build_ended(self, ticket_id: str, head: str) -> None:
        """Queue the head's checks; a ticket the review returned goes back to its evidence."""
        stages = self._services.get(StageService)
        returned_at = await stages.review_return_at(ticket_id)
        await self._services.get(CheckService).queue_head(
            ticket_id, head, review_fix=returned_at is not None
        )
        if returned_at is not None:
            await stages.fix_committed(ticket_id, returned_at=returned_at)

    async def review_ended(self, ticket_id: str, run_id: str, head: str) -> None:
        """Apply the review the run submitted: a pass records it, changes return the ticket."""
        await self._services.get(StageService).apply_review(ticket_id, run_id, head)

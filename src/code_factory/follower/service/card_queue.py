"""Show the current global hold even when the last plan predates a stop or resume."""

from collections.abc import Sequence
from typing import override

from code_factory.board.models import QueueNote
from code_factory.board.service import CardQueue
from code_factory.follower.rules import NOT_STARTED
from code_factory.follower.service import QueueService
from code_factory.platform.services import Services
from code_factory.runs.service import HALTED, RunService
from code_factory.team.service import TeamService


class QueueAdapter(CardQueue):
    """The board's current hold, the last queue plan and the team's claims."""

    def __init__(self, services: Services, queue: QueueService) -> None:
        self._services = services
        self._queue = queue

    @override
    async def queue_plan(self) -> dict[str, QueueNote]:
        decisions = await self._queue.decisions(timestamp=True)
        if decisions and await self._services.get(RunService).halted_at() is not None:
            return {ticket: QueueNote(note="agents are stopped") for ticket in decisions}
        return {
            ticket: QueueNote(
                note=d.reason,
                requires_owner=d.requires_owner,
                waiting_for_capacity=d.waiting_for_capacity,
                planned_at=d.planned_at,
            )
            for ticket, d in decisions.items()
            if d.reason.removeprefix(NOT_STARTED) != HALTED
        }

    @override
    async def holders(self, ticket_ids: Sequence[str]) -> dict[str, str]:
        return await self._services.get(TeamService).holders(list(ticket_ids))

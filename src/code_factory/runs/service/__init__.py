"""The runs service: the one public API of the module.

Other modules import this package and `code_factory.runs.models`, nothing else.
"""

from collections.abc import Sequence

from code_factory.platform.errors import BadRequestError
from code_factory.runs.models import Run, RunView, TicketLimits
from code_factory.runs.repository import RunRepository
from code_factory.runs.rules.budget import attempt_count, ticket_allowance
from code_factory.runs.service.ending import Ending
from code_factory.runs.service.permissions import PermissionService
from code_factory.runs.service.previews import PreviewService
from code_factory.runs.service.starting import HALTED, Starting


class RunService(Starting, Ending):
    """Starting, stopping and reading agent runs."""

    async def ticket_limits(self, repository: str) -> TicketLimits:
        """Configured resources for the scheduler to check against its batch of histories."""
        return (await self._ports.config.settings(repository)).ticket_limits

    @staticmethod
    def ticket_refusal(
        history: Sequence[RunView], limits: TicketLimits, stage: str, parallel: str
    ) -> str:
        """The admission decision before reserving an agent, verified again under the claim."""
        count = attempt_count(parallel, limits.attempts) if stage == "build" else 1
        return ticket_allowance(history, limits, stage, count).refusal

    async def reported_usage(self, run_id: str, tokens: int) -> Run | None:
        """Apply the broker's cumulative token reading on the owning factory."""
        async with self._uow() as session:
            return await RunRepository(session).reported_usage(run_id, self._factory_id, tokens)

    async def import_completed(self, runs: Sequence[Run]) -> None:
        """Import settled history without starting processes or replaying exit effects."""
        if any(
            run.exit_code is None
            or run.ended_at is None
            or run.settled_at is None
            or not run.started_at <= run.ended_at <= run.settled_at
            for run in runs
        ):
            raise BadRequestError("imported agent runs must be complete and settled")
        async with self._uow() as session:
            repository = RunRepository(session)
            for run in runs:
                await repository.insert(run)


__all__ = ["HALTED", "PermissionService", "PreviewService", "RunService"]

"""The `agents` module as the platform sees it."""

from pathlib import Path

from code_factory.agents import tables  # noqa: F401  # puts its tables on Base.metadata
from code_factory.agents.cli import agents_command, connections_command, secret_command
from code_factory.agents.routes import router
from code_factory.agents.service import AgentService
from code_factory.agents.service.undo_tokens import RosterUndo
from code_factory.platform.module import Module, Resources
from code_factory.platform.services import Services
from code_factory.team.models import TeamAgent
from code_factory.team.service import AgentSource
from code_factory.undo.service import UndoService


class _TeamAgents:
    """The team's view of the agents: its `TeamAgent` from each agent's facts."""

    def __init__(self, agents: AgentService, state_dir: Path | None = None) -> None:
        self._state_dir = state_dir
        self._agents = agents

    async def team_agents(self) -> list[TeamAgent]:
        """Every defined agent in roster order; `refusal` is the failed model check sentence."""
        roster = (
            await self._agents.dispatch_agents(self._state_dir)
            if self._state_dir is not None
            else await self._agents.team_agents()
        )
        return [TeamAgent(**facts.model_dump()) for facts in roster]


def _provide(services: Services, resources: Resources) -> None:
    agents = AgentService(resources.uow, factory_id=resources.settings.factory_id)
    services.add(AgentService, agents)
    services.add(
        RosterUndo, RosterUndo(services.get(UndoService), agents, resources.settings.factory_id)
    )
    settings = resources.settings
    services.add(
        AgentSource, _TeamAgents(agents, settings.state_dir if settings.factory_id else None)
    )


module = Module(
    name="agents",
    provide=_provide,
    commands=(agents_command, connections_command, secret_command),
    router=router,
)

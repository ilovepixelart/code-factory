"""Translate roster changes into the one-use undo tokens accepted by the board."""

from typing import Any

from code_factory.agents.models.answers import Changed as RosterChange
from code_factory.agents.models.answers import UndoStep
from code_factory.agents.service import AgentService
from code_factory.undo.models import Changed
from code_factory.undo.service import UndoService


class RosterUndo:
    """Bind stored inverses to the roster on the factory that issued them."""

    def __init__(self, undo: UndoService, agents: AgentService, factory_id: str) -> None:
        self._undo = undo
        self._kind = f"agents.roster:{factory_id}"
        self._agents = agents
        undo.register(self._kind, self._restore)

    async def offer(self, change: RosterChange) -> Changed:
        """Store the inverse server-side and give the client its redemption token."""
        if change.undo is None:
            return Changed(notice=change.notice, undo=None)
        return await self._undo.offer(
            self._kind, change.undo.model_dump(mode="json"), change.notice
        )

    async def _restore(self, payload: dict[str, Any], _by: str) -> None:
        await self._agents.undo(UndoStep.model_validate(payload))

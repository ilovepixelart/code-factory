"""State and workspace cleanup for one attempt to start a run."""

import logging
from dataclasses import dataclass, field

from code_factory.platform.errors import CodeFactoryError
from code_factory.runs.adapters.processes import Spawned
from code_factory.runs.models import Run, StartOptions
from code_factory.runs.ports import Given, RunPorts, Settings, TicketFacts, Tree

logger = logging.getLogger(__name__)


@dataclass
class StartAttempt:
    """One start's inputs and what its steps made, so a failure can undo each."""

    facts: TicketFacts
    stage: str
    options: StartOptions
    settings: Settings = field(default_factory=Settings)
    given: Given | None = None
    tree: Tree | None = None
    nudge: str | None = None
    remaining: float | None = None
    ticket_timeout: int | None = None
    run: Run | None = None
    spawned: Spawned | None = None
    attached: bool = False
    reserving_repair: bool = False
    lease_id: int | None = None
    count: int = 1

    def made(self) -> tuple[Run, Tree, Given]:
        """The run, its tree and its setup, once `_begin` made them."""
        assert self.run is not None  # noqa: S101  # `_begin` returned without raising
        assert self.tree is not None  # noqa: S101
        assert self.given is not None  # noqa: S101
        return self.run, self.tree, self.given

    async def _still_owns_start(self, ports: RunPorts) -> bool:
        return self.lease_id is None or await ports.teams.beat_start(self.facts.id, self.lease_id)

    async def remove_made(self, ports: RunPorts) -> None:
        """Remove the tree the start made, and the branch it gave the ticket on its first attempt.

        A removal that fails is logged: it must not hide why the start failed.
        """
        facts, tree = self.facts, self.tree
        if tree is None or not tree.made:
            return
        try:
            if not await self._still_owns_start(ports):
                return
            await ports.trees.remove(facts.repository, tree)
            if (
                self.stage != "spec"
                and self.options.attempt == 0
                and not facts.branch
                and await self._still_owns_start(ports)
            ):
                await ports.tickets.clear_branch(facts.id)
        except CodeFactoryError, OSError:
            logger.warning("the tree of a failed start of %s stays", facts.id, exc_info=True)

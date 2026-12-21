"""State and workspace cleanup for one attempt to start a run."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import (
    CodeFactoryError,
    ConflictError,
    DatabaseBusyError,
    DatabaseUnavailableError,
    UnavailableError,
)
from code_factory.platform.text import masked_summary
from code_factory.runs.adapters.processes import Spawned
from code_factory.runs.models import SPAWN_FAILED_CODE, UNKNOWN_CODE, Run, StartOptions
from code_factory.runs.ports import Given, RunPorts, Settings, TicketFacts, Tree
from code_factory.runs.repository import RunEnd, RunRepository
from code_factory.runs.rules.budget import ticket_allowance
from code_factory.runs.rules.recovery import EMPTY_BUILD_LIMIT, empty_build_head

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
    empty_build_head: str = ""
    diagnostic_retry: bool = False
    run: Run | None = None
    building_command: bool = False
    spawned: Spawned | None = None
    attached: bool = False
    reserving_repair: bool = False
    lease_id: int | None = None
    count: int = 1

    def abandoned(self, failure: BaseException, at: datetime) -> RunEnd:
        """Count command and spawn errors separately from cancellation or a lost claim."""
        code = UNKNOWN_CODE
        during_spawn = self.attached and self.spawned is None
        if (
            (self.building_command or during_spawn)
            and isinstance(failure, (OSError, UnavailableError))
            and not isinstance(failure, (DatabaseBusyError, DatabaseUnavailableError))
        ):
            code = SPAWN_FAILED_CODE
        reason = masked_summary(str(failure)) or type(failure).__name__
        return RunEnd(exit_code=code, ended_at=at, halted=reason)

    async def prepare_history(self, uow: UnitOfWork, count: int) -> None:
        """Read shared history once after claiming, before any attempt makes a tree."""
        limits = self.settings.ticket_limits
        retry = self.options.retry_run if self.stage == "build" else ""
        ordinary_build = (
            self.stage == "build"
            and count == 1
            and not self.options.attempt
            and self.options.prompt is None
            and self.options.repair is None
        )
        if not limits.enabled and not retry and not ordinary_build:
            return
        async with uow() as session:
            history = await RunRepository(session).for_ticket(
                self.facts.number, limit=None if limits.enabled else EMPTY_BUILD_LIMIT
            )
        if ordinary_build and not retry and history:
            # Manual restarts have no retry link. Never manufacture one in the event.
            retry = history[0].id
        self.empty_build_head = empty_build_head(history, retry)
        allowance = ticket_allowance(history, limits, self.stage, count)
        if allowance.refusal:
            raise ConflictError(allowance.refusal)
        self.ticket_timeout = allowance.timeout

    def recovery_event(self) -> dict[str, str]:
        """Label only handoffs actually appended to this Build."""
        if self.stage != "build" or not (self.diagnostic_retry or self.options.retry_run):
            return {}
        return {"recovery_strategy": "diagnose" if self.diagnostic_retry else "inspect"}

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


def recovery_handoff(stage: str, *, diagnostic: bool = False) -> str:
    """Use only recorded outcomes, never another agent's private output."""
    if stage == "build" and diagnostic:
        return (
            "Build recovery. Two consecutive attempts on this commit recorded no commits "
            "or pending edits. Check current work, requirements and discussion first. "
            "Reproduce the smallest unmet acceptance criterion with a focused check before "
            "editing. If it fails, fix the demonstrated gap, rerun the check and commit. "
            "If it already passes, report the evidence instead of making an empty commit. "
            "Ask only for a missing decision that blocks progress, once."
        )
    if stage == "build":
        return (
            "Build recovery. The previous run produced no verifiable committed change. "
            "Inspect the current branch, existing commits, pending edits and checks first. "
            "Preserve work already done. Try a different approach to the smallest missing "
            "requirement, test it and commit the change. If already complete or blocked, "
            "report the evidence without creating an empty commit."
        )
    if stage == "review":
        return (
            "Review recovery. The previous run finished without submitting a verdict. "
            "Review the checked commit independently. Submit the evidence and verdict "
            "using `submit_review` once and confirm it was recorded. A text reply "
            "alone does not submit a review."
        )
    return (
        "Spec recovery. The previous run finished without a commit, pending edits, "
        "or recorded document progress. Check current ticket documents, discussion "
        "and owner decisions first. Preserve existing work. Try a different approach "
        "and save the smallest missing part of the specification. If blocked, record "
        "the evidence and the exact decision needed without repeating an open question."
    )


def blocked_refusal(waiting: tuple[str, ...]) -> str | None:
    """Why a ticket waiting on unfinished blockers cannot start an agent."""
    if not waiting:
        return None
    verb = "which is" if len(waiting) == 1 else "which are"
    return f"blocked by {', '.join(waiting)}, {verb} not done"

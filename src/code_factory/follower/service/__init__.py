"""The follower's public API: `FollowerService` and `QueueService`."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from code_factory.follower.models import Card, PassReport, Planned
from code_factory.follower.ports import FollowerPorts
from code_factory.follower.repository import Leader, QueueRepository
from code_factory.follower.rules import NOT_STARTED, recurring_due
from code_factory.follower.rules.queue import iter_queue
from code_factory.follower.service.checkouts import CheckoutRetries
from code_factory.git.models import CheckoutBlockedError, SetupFailedError
from code_factory.platform.background import PassObserver
from code_factory.platform.db import UnitOfWork
from code_factory.platform.deadlines import dispatch_timeout
from code_factory.platform.errors import (
    CodeFactoryError,
    DatabaseBusyError,
    DatabaseUnavailableError,
    StaleDispatchError,
)
from code_factory.platform.text import masked_summary
from code_factory.runs.models import StartupEvent

logger = logging.getLogger(__name__)

STEP_S = 120.0
STEPS = (
    "collect",
    "keep_leases",
    "observe",
    "file_failures",
    "start_queued",
    "file_recurring",
    "file_scorers",
)


DISPATCH = "start_queued"
MAINTENANCE = tuple(step for step in STEPS if step != DISPATCH)


def utc_now() -> datetime:
    """Now, in UTC."""
    return datetime.now(UTC)


class QueueService:
    """The queue plan the board cards and the inbox read."""

    def __init__(self, uow: UnitOfWork, factory_id: str = "") -> None:
        self._factory_id = factory_id
        self._uow = uow

    async def plan(self) -> dict[str, str]:
        """Each queued ticket's note: `''` next up, the cap that holds it, or why it waits."""
        return {ticket: decision.reason for ticket, decision in (await self.decisions()).items()}

    async def decisions(self, *, timestamp: bool = False) -> dict[str, Planned]:
        """Read the decisions from the most recent scheduler pass."""
        async with self._uow() as session:
            return await QueueRepository(session, self._factory_id).decisions(timestamp=timestamp)

    async def owner_actions(self) -> dict[str, str]:
        """Explanations for decisions the scheduler marked for the owner."""
        async with self._uow() as session:
            notes = await QueueRepository(session, self._factory_id).owner_notes()
        return {ticket: note.removeprefix(NOT_STARTED) for ticket, note in notes.items()}

    async def write(
        self, notes: dict[str, str], now: datetime, *, owner: set[str] | None = None
    ) -> None:
        """Replace the plan, writing only what changed."""
        attention = owner or set()
        await self.write_decisions(
            {
                ticket: Planned(id=ticket, reason=note, requires_owner=ticket in attention)
                for ticket, note in notes.items()
            },
            now,
        )

    async def write_decisions(self, decisions: dict[str, Planned], now: datetime) -> None:
        """Persist the reason and routing of each current scheduler decision together."""
        async with self._uow() as session:
            await QueueRepository(session, self._factory_id).replace(decisions, now)


class FollowerService:
    """One leader per installation runs the board loop in each schema."""

    def __init__(  # noqa: PLR0913  # scheduler ports, installation and readiness
        self,
        uow: UnitOfWork,
        ports: FollowerPorts,
        queue: QueueService,
        clock: Callable[[], datetime] = utc_now,
        *,
        factory_id: str = "",
        readiness: Callable[[], Awaitable[dict[str, str]]] | None = None,
        on_hold: Callable[[StartupEvent], None] | None = None,
        preflight: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:
        self._failures: dict[str, tuple[str, ...]] = {}
        self._readiness = readiness
        self._on_hold = on_hold
        self._checkouts = CheckoutRetries()
        self._holds: dict[str, tuple[str, str, bool, str]] = {}
        self._preflight = preflight
        self._factory_id = factory_id
        self._uow = uow
        self._ports = ports
        self._queue = queue
        self._clock = clock
        self._wake = asyncio.Event()

    def wake(self) -> None:
        """Run the next pass now."""
        self._wake.set()

    async def run_pass(self, steps: tuple[str, ...] = STEPS) -> PassReport:
        """One pass, steps in order; a failing step is logged and the rest run."""
        if self._factory_id:
            async with self._uow() as session:
                key = "shared-follower-pass" if DISPATCH in steps else "shared-follower-maintenance"
                if not await QueueRepository(session, self._factory_id).try_pass(key):
                    return PassReport(
                        steps=dict.fromkeys(steps, "another Factory is running this pass")
                    )
                return await self._run_steps(steps)
        return await self._run_steps(steps)

    async def _run_steps(self, steps: tuple[str, ...]) -> PassReport:
        report: dict[str, str] = {}
        failed: list[str] = []
        for step in steps:
            work: Callable[[], Awaitable[str]] = getattr(self, f"_{step}")
            try:
                limit = dispatch_timeout if step == DISPATCH else asyncio.timeout
                async with limit(STEP_S):
                    report[step] = await work()
            except (CodeFactoryError, OSError) as error:
                reason = str(error) or type(error).__name__
                if isinstance(error, TimeoutError) and not str(error):
                    reason = f"{step} timed out (step budget {STEP_S:g}s excluding setup)"
                logger.warning("follower: step %s failed: %s", step, reason)
                report[step] = f"failed: {reason}"
                failed.append(step)
        return PassReport(steps=report, failed_steps=tuple(failed))

    async def _collect(self) -> str:
        return f"{await self._ports.work.collect()} ended"

    async def _keep_leases(self) -> str:
        return f"{await self._ports.work.keep()} kept"

    async def _observe(self) -> str:
        return f"{await self._ports.work.observe()} observed"

    async def _start_queued(self) -> str:
        board = self._ports.board
        cards = await board.cards()
        self._checkouts.reconcile(cards)
        if not cards:
            self._holds.clear()
            await self._queue.write({}, self._clock())
            return "0 started of 0 planned"
        occupied: set[str] = set()
        plan = iter_queue(
            cards,
            await board.active(),
            slots=await board.slots(),
            overall=await board.overall(),
            limits=await board.limits(),
            rule=await board.rule([c.id for c in cards]),
            now=self._clock(),
            occupies_slot=occupied.__contains__,
        )
        readiness = await self._readiness() if self._readiness is not None else None
        by_id = {card.id: card for card in cards}
        decisions: dict[str, Planned] = {}
        started = 0
        for planned in plan:
            card = by_id[planned.id]
            blocker = (
                ""
                if readiness is None
                else readiness.get(
                    card.repository, "Waiting for a current Factory readiness report"
                )
            )
            if blocker and not planned.reason:
                outcome = Planned(id=planned.id, reason=blocker, requires_owner=True)
            else:
                outcome = await self._start(planned, card)
            decisions[planned.id] = outcome
            if not outcome.reason:
                occupied.add(planned.id)
                started += 1
            elif not planned.reason and any(
                run.active and run.ticket_id == planned.id for run in await board.active()
            ):
                occupied.add(planned.id)
        self._log_holds(by_id, decisions)
        await self._queue.write_decisions(decisions, self._clock())
        return f"{started} started of {len(decisions)} planned"

    def _log_holds(self, cards: dict[str, Card], decisions: dict[str, Planned]) -> None:
        """Log transitions once, even when the scheduler polls the same queue repeatedly."""
        current = {}
        for ticket, decision in decisions.items():
            if not decision.reason:
                continue
            card = cards[ticket]
            stage = card.run_stage or card.stage
            failed = card.failed_run
            run_id = failed.id if failed else ""
            state = (stage, decision.reason, decision.requires_owner, run_id)
            current[ticket] = state
            if self._holds.get(ticket) != state:
                self._report_hold(ticket, card, decision, stage, run_id)
        self._holds = current

    def _report_hold(
        self, ticket: str, card: Card, decision: Planned, stage: str, run_id: str
    ) -> None:
        failed = card.failed_run
        reason = masked_summary(decision.reason, 300)
        if self._on_hold:
            self._on_hold(
                StartupEvent(
                    at=self._clock(),
                    ticket=ticket,
                    repository=card.repository,
                    stage=stage,
                    source="Queue",
                    run_id=run_id,
                    agent=failed.agent if failed else "",
                    reason=reason,
                )
            )
        logger.log(
            logging.WARNING if decision.requires_owner else logging.INFO,
            "dispatch refused ticket=%s stage=%s next=%s repository=%s: %s",
            ticket,
            stage,
            "owner" if decision.requires_owner else "scheduler",
            card.repository,
            reason,
        )

    async def _start(self, planned: Planned, card: Card) -> Planned:
        if planned.reason:
            return planned
        if wait := self._checkouts.wait(card.id, self._clock()):
            return wait
        return await self._try_start(planned, card)

    async def _try_start(self, planned: Planned, card: Card) -> Planned:
        stage = card.run_stage or card.stage
        try:
            if self._preflight is not None:
                reason = await self._preflight(card.repository)
                if reason:
                    return Planned(id=planned.id, reason=reason, requires_owner=True)
            await self._ports.work.start(
                planned.id,
                stage,
                card.repair,
                expected_head=card.review_head,
                retry_run=card.retry_run if stage == card.stage else "",
            )
        except DatabaseBusyError, DatabaseUnavailableError:
            raise  # The pass reports infrastructure failures and retries on its next tick.
        except TimeoutError:
            raise
        except OSError as error:
            return Planned(
                id=planned.id,
                reason=f"{NOT_STARTED}check checkout and runtime ({type(error).__name__})",
                requires_owner=True,
            )
        except (CheckoutBlockedError, SetupFailedError) as error:
            return self._checkouts.failed(card, self._clock(), str(error))
        except StaleDispatchError as stale:
            return Planned(id=planned.id, reason=str(stale))
        except CodeFactoryError as refused:
            return Planned(
                id=planned.id,
                reason=f"{NOT_STARTED}{masked_summary(str(refused))}",
                requires_owner=True,
            )
        self._checkouts.started(card.id)
        return planned

    async def _file_recurring(self) -> str:
        filing, filed = self._ports.filing, 0
        for repository in await filing.repositories():
            entries = await filing.recurring(repository)
            if not entries:
                continue
            for fields in recurring_due(entries, await filing.sources(repository), self._clock()):
                await filing.file(repository, fields)
                filed += 1
        return f"{filed} filed"

    async def _file_scorers(self) -> str:
        filing, filed = self._ports.filing, 0
        for repository in await filing.repositories():
            for fields in await filing.scorer_firings(repository):
                await filing.file(repository, fields)
                filed += 1
        return f"{filed} filed"

    async def _file_failures(self) -> str:
        filing, filed = self._ports.filing, 0
        failures = await filing.failures(await filing.repositories())
        for repository, candidates in failures.items():
            known = await filing.sources(repository)
            if any(source.startswith("main:") for source in known):
                await filing.retire_recovered(repository)
            for fields in candidates:
                if fields["source"] in known:
                    continue
                await filing.file(repository, fields)
                known.add(str(fields["source"]))
                filed += 1
        return f"{filed} filed"

    async def _is_leader(
        self, lead: Callable[[], Awaitable[bool]], report: PassObserver | None
    ) -> bool:
        try:
            async with asyncio.timeout(STEP_S):
                return await lead()
        except Exception:
            logger.exception("follower: leadership check failed")
            if report is not None:
                report(("leadership",))
            return False

    async def _pass(self, steps: tuple[str, ...], report: PassObserver | None) -> None:
        try:
            outcome = await self.run_pass(steps)
            failed = outcome.failed_steps
        except Exception as error:
            # Keep the long-lived worker alive. Cancellation still escapes this boundary.
            logger.exception("follower pass failed for %s", steps)
            failed = (steps[0] if len(steps) == 1 else "maintenance", type(error).__name__)
        # Maintenance and dispatch finish independently. A healthy heartbeat
        # must not clear an unresolved failure in the other lane.
        lane = DISPATCH if DISPATCH in steps else "maintenance"
        self._failures[lane] = failed
        if report is not None:
            report(
                tuple(problem for lane_errors in self._failures.values() for problem in lane_errors)
            )

    async def run(
        self,
        every: float,
        lead: Callable[[], Awaitable[bool]],
        *,
        report: PassObserver | None = None,
    ) -> None:
        """The long task: lead, pass, wait `every` seconds or a wake; never ends on its own."""
        dispatch: asyncio.Task[None] | None = None
        try:
            while True:
                if dispatch is not None and dispatch.done():
                    dispatch.result()
                    dispatch = None
                if await self._is_leader(lead, report):
                    await self._pass(MAINTENANCE, report)
                    if dispatch is None:
                        dispatch = asyncio.create_task(self._pass((DISPATCH,), report))
                        await asyncio.sleep(0)
                elif dispatch is not None:
                    dispatch.cancel()
                    await asyncio.gather(dispatch, return_exceptions=True)
                    dispatch = None
                await self._wait(every)
        finally:
            if dispatch is not None:
                dispatch.cancel()
                await asyncio.gather(dispatch, return_exceptions=True)

    async def _wait(self, every: float) -> None:
        try:
            async with asyncio.timeout(max(every, 2.0)):
                await self._wake.wait()
        except TimeoutError:
            pass
        self._wake.clear()


__all__ = ["FollowerService", "Leader", "QueueService"]

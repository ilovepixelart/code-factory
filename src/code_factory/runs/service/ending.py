"""Ending runs: stop one or all, collect the ones that ended, and run what an end sets off."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from code_factory.agents.service import StartKit
from code_factory.platform.errors import CodeFactoryError, NotFoundError, UnavailableError
from code_factory.platform.text import masked
from code_factory.runs.adapters import files
from code_factory.runs.models import (
    BUILD_UNVERIFIED_CODE,
    BUILD_UNVERIFIED_REASON,
    SPAWN_FAILED_CODE,
    STOPPED_CODE,
    TIMEOUT_CODE,
    UNKNOWN_CODE,
    Ended,
    Run,
    StartupEvent,
)
from code_factory.runs.repository import HaltRepository, RunEnd, RunRepository
from code_factory.runs.rules.budget import limit_until
from code_factory.runs.rules.endings import ended_event, failure_context
from code_factory.runs.rules.records import state_of
from code_factory.runs.rules.skill_reads import skill_requests
from code_factory.runs.service.build_collection import BuildCollection, tree_of
from code_factory.stages.models import MissingReviewSubmissionError

logger = logging.getLogger(__name__)

UNSPAWNED_AFTER = timedelta(seconds=60)
LOG_WINDOW = 1024 * 1024
NEVER_STARTED = "the run never recorded a process, so the board ended it"


@dataclass(frozen=True)
class _Facts:
    """What the run's log and tree say once it ended."""

    end: RunEnd
    limit: datetime | None


class Ending(BuildCollection):
    """Stopping, halting and collecting."""

    async def stop(self, run_id: str) -> Run:
        """End a run: SIGTERM its group, SIGKILL after the grace, record the stop.

        An ended run is returned unchanged. Concurrent stops of one run are one.
        """
        return await self._stop(run_id, "")

    async def halt_run(self, run_id: str, reason: str) -> bool:
        """Stop a run and record why; `False` for an unknown or ended run."""
        try:
            before = await self.get(run_id)
        except NotFoundError:
            return False
        if before.exit_code is not None:
            return False
        await self._stop(run_id, reason)
        return True

    async def _stop(self, run_id: str, halted: str) -> Run:
        lock = self._stopping.setdefault(run_id, asyncio.Lock())
        try:
            async with lock:
                current = await self.get(run_id)
                if current.exit_code is not None:
                    return current
                if current.factory_id != self._factory_id:
                    async with self._uow() as session:
                        store = RunRepository(session)
                        await store.request_stop(current.id, halted)
                        return await store.get(current.id) or current
                return await self._stopped(current, halted)
        finally:
            self._stopping.pop(run_id, None)

    async def _stopped(self, run: Run, halted: str) -> Run:
        target = self._target(run)
        if target is not None:
            await self._registry.stop(target)
        redirected = await self._redirection(run)
        facts = await self._facts(run, STOPPED_CODE, halted=redirected or halted)
        ended = await self._end(run, facts)
        if ended is None:
            return await self.get(run.id)
        await self._settle(ended)
        return await self.get(run.id)

    async def _redirection(self, run: Run) -> str:
        """The git sentence when the tree's git folder was redirected; empty when it was not.

        A tree the board no longer records is not a reason to leave a killed agent's row active.
        """
        try:
            return await self._ports.trees.redirection(run.repository, tree_of(run))
        except CodeFactoryError:
            logger.warning("the tree of run %s could not be checked at its stop", run.id)
            return ""

    async def stop_all(self, by: str) -> list[str]:
        """Hold every agent, then end every active run; the ids of the runs stopped."""
        async with self._uow() as session:
            await HaltRepository(session).halt(by, self._clock())
        try:
            await self.collect()
        except Exception:
            # A run that cannot be collected must not keep the others running.
            logger.exception("the collection before a halt failed")
        async with self._uow() as session:
            active = await RunRepository(session).active()
        await self._end_groups(active)
        stopped: list[str] = []
        for run in active:
            result = await self._stop(run.id, "")
            if result.exit_code is not None:
                stopped.append(run.id)
        return stopped

    async def _end_groups(self, runs: list[Run]) -> None:
        """End every run's process group at once; the records follow one by one."""
        async with asyncio.TaskGroup() as group:
            for run in runs:
                if (target := self._target(run)) is not None:
                    group.create_task(self._registry.stop(target))

    async def resume(self) -> None:
        """Let agents start again; a second call changes nothing."""
        async with self._uow() as session:
            await HaltRepository(session).resume()

    async def collect(self) -> list[Ended]:
        """One pass: end every run that finished, run the effects of every unsettled end.

        Single flight: a pass started while one runs waits and then finds nothing to do.
        """
        async with self._pass:
            async with self._uow() as session:
                store = RunRepository(session)
                active = await store.active(self._factory_id)
                pending = await store.unsettled(self._factory_id)
            ended: list[Ended] = []
            for run in active:
                try:
                    if run.stop_requested is not None and run.pid is not None:
                        await self._stop(run.id, run.stop_requested)
                        continue
                    result = await self._collect_one(run)
                except (CodeFactoryError, OSError) as error:
                    logger.warning("run %s collection will retry: %s", run.id, masked(str(error)))
                    continue
                if result is not None:
                    ended.append(result)
            for run in pending:
                await self._try_settle(run)
            return ended

    async def _try_settle(self, run: Run) -> None:
        try:
            await self._settle(run)
        except (CodeFactoryError, OSError) as error:
            logger.warning(
                "the end of run %s could not be settled; it will be retried: %s",
                run.id,
                masked(str(error)),
            )

    async def _exit_of(self, run: Run) -> int | None:
        """The code a run ended with, or `None` while it still runs."""
        target = self._target(run)
        if target is None and run.started_at > self._clock() - UNSPAWNED_AFTER:
            return None
        recorded = await files.read_exit(self.exit_file_of(run))
        if recorded is not None or target is None:
            return UNKNOWN_CODE if recorded is None else recorded
        if await self._registry.alive(target):
            return None
        held = self._registry.returncode(target.pid)
        # A detached wrapper can publish its exit during the liveness probe.
        code = held if held is not None else await files.read_exit(self.exit_file_of(run))
        return UNKNOWN_CODE if code is None else code

    async def _collect_one(self, run: Run) -> Ended | None:
        code = await self._exit_of(run)
        if code is None:
            return None
        halted = NEVER_STARTED if run.pid is None else ""
        if code == TIMEOUT_CODE:
            halted = "the run exceeded its time limit"
        facts = await self._facts(run, code, halted=halted)
        ended = await self._end(run, facts)
        if ended is None:
            return None
        await self._try_settle(ended)
        return Ended(
            run=await self.get(run.id),
            limit_until=facts.limit,
            stopped=state_of(ended) == "stopped",
        )

    async def _end(self, run: Run, facts: _Facts) -> Run | None:
        diagnostic = ""
        path = self.local_log(run)
        if self._factory_id and path is not None and not path.is_symlink():
            try:
                tail = await files.read_tail(path, 32768)
                if tail is not None:
                    diagnostic = (await asyncio.to_thread(masked, tail))[-8192:].replace("\x00", "")
            except OSError:
                logger.warning("could not collect shared diagnostic for %s", run.id)
        async with self._uow() as session:
            return await RunRepository(session).end(run.id, facts.end, shared_tail=diagnostic)

    async def _facts(self, run: Run, code: int, *, halted: str) -> _Facts:
        agents = self._ports.agents
        now = self._clock()
        usage = await agents.log_usage(Path(run.log))
        given = await self._given(run)
        cost, estimated = usage.cost, False
        if cost is None and usage.input_tokens is not None and given is not None:
            price = StartKit.agent_price(given.input_price, given.output_price, local=given.local)
            if price is not None:
                parts = (usage.input_tokens or 0, usage.output_tokens or 0)
                cost, estimated = StartKit.estimate(price, parts), True
        code, halted = await self._formatted_exit(run, code, halted)
        refused = await self._fetched_back(run)  # the commits are read in the main repository
        commits, dirty = await self._tree_facts(run)
        limit = None if code == TIMEOUT_CODE else await self._limit(run, now)
        if code == TIMEOUT_CODE:
            code = STOPPED_CODE
        if (
            code == 0
            and limit is None
            and run.stage == "build"
            and (
                commits is None
                or not commits
                or dirty
                or refused
                or not await self._build_changed(run, commits[-1])
            )
        ):
            code = BUILD_UNVERIFIED_CODE
        return _Facts(
            end=RunEnd(
                exit_code=code,
                ended_at=now,
                cost=cost,
                cost_estimated=estimated,
                tokens=usage.tokens,
                cache_read=usage.cache_read,
                turns=usage.turns,
                model=usage.model,
                uncommitted=dirty and not bool(commits),
                commits=commits,
                halted=halted or None,
                limited_until=limit,
                looping=False if code == STOPPED_CODE else None,
            ),
            limit=limit,
        )

    async def _limit(self, run: Run, now: datetime) -> datetime | None:
        text = await files.read_tail(Path(run.log), LOG_WINDOW)
        found = None if text is None else self._ports.agents.usage_limit(text)
        if found is None:
            return None
        settings = await self._ports.config.settings(run.repository)
        until = limit_until(found.reset, now.timestamp(), settings.limit_wait_s)
        return datetime.fromtimestamp(until, UTC)

    def _record_run_failure(self, run: Run, tail: str | None, reason: str) -> None:
        """Keep failure evidence even if the agent never registered a session."""
        if not run.ticket_key or run.exit_code is None or state_of(run) != "failed":
            return
        log = tail or ""
        wrapper_error = run.exit_code in {126, 127} and log.startswith(
            ("agent launch failed (", "claude: not found", "codex: not found")
        )
        self.record_startup(
            StartupEvent(
                at=self._clock(),
                ticket=run.ticket_key,
                repository=run.repository,
                stage=run.stage,
                source="Launch" if wrapper_error or run.exit_code == SPAWN_FAILED_CODE else "Run",
                run_id=run.id,
                agent=run.agent,
                reason=masked(log.splitlines()[0][:300]) if wrapper_error else reason,
            )
        )

    async def _settle(self, run: Run) -> None:
        """The effects of an end, each safe to repeat: a crash between them runs them again."""
        ports = self._ports
        target = self._target(run)
        if target is not None:
            self._registry.end_leftovers(target)
        await ports.tokens.revoke(run.id)
        stopped = state_of(run) == "stopped"
        data = ended_event(run, stopped=stopped)
        tail = await files.read_tail(Path(run.log), LOG_WINDOW)
        if requests := skill_requests(tail or ""):
            data["skill_requests"] = requests
        partial_build = (
            run.stage == "build"
            and bool(run.commits)
            and await ports.flow.asked_for_decision(run.ticket_key, run.id)
        )
        if partial_build:
            data["partial_build"] = True
        if run.exit_code == BUILD_UNVERIFIED_CODE:
            data["reason"] = run.halted or BUILD_UNVERIFIED_REASON
        elif run.halted:
            data["reason"] = run.halted
        elif run.exit_code is not None and run.exit_code != 0 and not stopped:
            data["reason"] = failure_context(tail or "", run.exit_code)
        self._record_run_failure(run, tail, str(data.get("reason", "")))
        await ports.tickets.record_event(run.ticket_key, "run.ended", run.id, data, self._clock())
        # Abandonment already released the tree. A retry can own the same path by now.
        if run.exit_code != SPAWN_FAILED_CODE:
            await self._settle_workspace(run, stopped=stopped, partial_build=partial_build)
        await files.remove(self.patterns_path(run.id))
        await ports.teams.end_claim(run.ticket_key, run.id)
        async with self._uow() as session:
            await RunRepository(session).settle(run.id, self._clock())

    async def _settle_workspace(self, run: Run, *, stopped: bool, partial_build: bool) -> None:
        ports = self._ports
        refused = await self._fetched_back(run)
        if refused:
            await ports.tickets.record_event(
                run.ticket_key,
                "branch_refused",
                run.id,
                {"run": run.id, "reason": refused},
                self._clock(),
            )
        if run.limited_until is not None:
            until: dict[str, object] = {"run": run.id, "until": run.limited_until.isoformat()}
            await ports.tickets.record_event(
                run.ticket_key, "run.limited", run.id, until, self._clock()
            )
        if stopped:
            await self._snapshot(run)
        elif not partial_build:
            await self._next_step(run, fetched=not refused)

    async def _next_step(self, run: Run, *, fetched: bool) -> None:
        """Hand Spec to Build, fetched Build commits to checks, and Review to its verdict.

        Temporary failures leave the run unsettled. A refusal is recorded before settling.
        """
        flow, commits = self._ports.flow, run.commits or []
        try:
            if (
                run.stage == "build"
                and run.attempt == 0
                and commits
                and fetched
                and run.exit_code != BUILD_UNVERIFIED_CODE
            ):
                await flow.build_ended(run.ticket_key, commits[-1])
            elif run.stage == "spec" and state_of(run) == "finished" and fetched and run.branch:
                await flow.spec_ended(run.ticket_key, run.branch)
            elif run.stage == "review":
                await flow.review_ended(run.ticket_key, run.id, run.head)
        except UnavailableError:
            raise
        except CodeFactoryError as refused:
            reason = masked(str(refused))
            data: dict[str, object] = {"run": run.id, "stage": run.stage, "reason": reason}
            if isinstance(refused, MissingReviewSubmissionError):
                data.update(code=refused.code, head=run.head)
            await self._ports.tickets.record_event(
                run.ticket_key,
                "run.handoff_refused",
                run.id,
                data,
                self._clock(),
            )
            logger.warning("the end of run %s set nothing off: %s", run.id, reason)

    async def _snapshot(self, run: Run) -> None:
        try:
            await self._ports.trees.save(run.repository, run.ticket_key, tree_of(run))
        except CodeFactoryError:
            logger.warning(
                "the unfinished work of run %s could not be saved", run.id, exc_info=True
            )

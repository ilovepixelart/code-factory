"""Running a queued check: the heartbeat, the snapshot, the kill policy and the conclusion."""

import asyncio
import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from code_factory.checks.adapters import SetupFailedError
from code_factory.checks.models import (
    FIX_CHECK_REQUEST,
    MAIN,
    CheckRun,
    Judged,
    Ran,
    RunState,
    Scope,
)
from code_factory.checks.rules import kill_policy
from code_factory.checks.rules.recovery import failure_kind
from code_factory.checks.service.command import Attempt, Place
from code_factory.checks.service.config import RunConfig, run_config
from code_factory.checks.service.permit import Permit
from code_factory.checks.service.releasing import ReleasingMixin
from code_factory.platform.errors import CodeFactoryError, ConflictError
from code_factory.platform.text import masked

logger = logging.getLogger(__name__)
ATTEMPTS = 2


def _recovery(runs: list[Ran], text: str | None) -> tuple[bool, dict[str, Any]]:
    """System kills and transient failures share one retry budget."""
    action = kill_policy(runs)
    if action.rerun:
        return True, dict(action.record_kill or {})
    kind = failure_kind(runs[-1].code, text)
    if kind in {"infrastructure", "flaky"}:
        return len(runs) < ATTEMPTS, {"outcome": kind}
    return False, {"kills": action.kills} if action.kills else {}


class PipelineMixin(ReleasingMixin):
    """`execute`: one queued row, start to end."""

    async def run_now(self, check_id: int) -> CheckRun:
        """Execute a queued row in the caller: the CLI and tests; the supervisor does the same."""
        return await self.execute(check_id)

    async def execute(self, check_id: int) -> CheckRun:
        """Run the queued check `check_id` here and answer its row.

        A row already ended is answered as it is. A cancelled run is `lost` and writes no record;
        its head is due again.
        """
        async with self._db() as store:
            adopted = await store.runs.adopt(check_id, self._owner, self._now())
        row = await self._row(check_id)
        if not adopted or row.state not in {RunState.QUEUED, RunState.RUNNING}:
            return row
        beat = (
            asyncio.create_task(self._beat(check_id), name=f"check-beat-{check_id}")
            if self._group is None
            else None
        )
        current = asyncio.current_task()
        if current is not None:
            self._running[check_id] = current
        permit = Permit(self._slots)
        self._permits[check_id] = permit
        try:
            await permit.acquire()
            await self._pipeline(row)
        except BaseException:
            await self._lose(check_id)
            raise
        finally:
            if beat is not None:
                beat.cancel()
                await asyncio.gather(beat, return_exceptions=True)
            permit.release()
            self._permits.pop(check_id, None)
            self._running.pop(check_id, None)
            self._trees.pop(check_id, None)
        return await self._row(check_id)

    async def _beat(self, check_id: int | None = None) -> None:
        """Refresh leases for supervised checks, or for one standalone check."""
        while True:
            await asyncio.sleep(self._opts.heartbeat_s)
            ids = list(self._running) if check_id is None else [check_id]
            if not ids and not self._admitted:
                continue
            try:
                async with asyncio.timeout(self._opts.heartbeat_s), self._db() as store:
                    await store.runs.beat(ids, self._owner, self._now(), queued=check_id is None)
            except Exception:  # a missed batch must not stop the supervisor
                logger.warning("the heartbeat of %d checks failed", len(ids), exc_info=True)

    async def _pipeline(self, row: CheckRun) -> None:
        await self._policy.refresh()
        root = await self._root(row.repository)
        config = run_config(await self._deps.settings.load(root))
        if row.subject == MAIN:
            await self._run_main(row, root, config)
        else:
            await self._run_ticket(row, root, config)

    async def _run_ticket(self, row: CheckRun, root: Path, config: RunConfig) -> None:
        try:
            config, revision = await self._ticket_command(row, config)
        except ConflictError as error:
            log = self._logs.path_for(row.repository, row.subject, time.time_ns())
            await self._logs.write(log, f"gate: blueprint failed: {error}\n")
            judged = Judged(head=row.commit, tree="", tree_id=row.tree_id)
            await self._conclude(row, await self._attempt_of(judged, 1, log, slept=False), {})
            return
        await self._run_attempts(row, root, config, revision)

    async def _ticket_command(self, row: CheckRun, config: RunConfig) -> tuple[RunConfig, str]:
        selected = await self._blueprint(await self._ticket(row.subject))
        if selected is None or row.scope is not Scope.REACHED:
            return config, ""
        if not config.sandboxed or config.command(row.scope) != selected.command:
            msg = "the blueprint check configuration changed before execution"
            raise ConflictError(msg)
        regression = await self._regression(row.subject, selected)
        command = f"(\n{regression}\n) && (\n{selected.command}\n)"
        commands = {**config.commands, row.scope: command}
        return replace(config, commands=commands), selected.revision

    async def _run_attempts(
        self, row: CheckRun, root: Path, config: RunConfig, revision: str
    ) -> None:
        runs: list[Ran] = []
        base = time.time_ns()
        for attempt_number in range(ATTEMPTS):
            attempt = await self._attempt(row, root, config, base + attempt_number)
            runs.append(attempt.ran)
            retry, extra = _recovery(runs, attempt.text)
            if retry:
                await self._record(row, attempt, extra)
                continue
            self._metadata(row, config, revision, attempt, extra)
            await self._conclude(row, attempt, extra)
            if (
                row.scope is Scope.FAST
                and row.requested_by == FIX_CHECK_REQUEST
                and attempt.ran.code == 0
            ):
                await self.queue_head(row.subject, row.commit)
            return

    @staticmethod
    def _metadata(
        row: CheckRun, config: RunConfig, revision: str, attempt: Attempt, extra: dict[str, Any]
    ) -> None:
        if config.quality and row.scope is Scope.REACHED:
            extra["quality"] = config.quality
        if revision:
            extra["blueprint"] = revision
        elif attempt.ran.code != 0 and not config.quality:
            extra["command"] = masked(config.command(row.scope))

    async def _attempt(self, row: CheckRun, root: Path, config: RunConfig, second: int) -> Attempt:
        """One snapshot of the head and one run of the command on it."""
        log = self._logs.path_for(row.repository, row.subject, second)

        async def started(head: str) -> None:
            await self._post_started(row, head)

        try:
            refusal = await self._spec_refusal(row.repository, row.subject, row.commit)
            if refusal is not None:
                await self._logs.write(
                    log, f"gate: spec-lock starts\n{refusal}\ngate: spec-lock failed (exit 1)\n"
                )
                judged = Judged(head=row.commit, tree="", tree_id=row.tree_id)
                return await self._attempt_of(judged, 1, log, slept=False)
            async with self._workspaces.snapshot(
                row.repository, row.commit, row.subject, config.setup
            ) as space:
                self._trees[row.id] = str(space.path)
                place = Place(row, root, config, space.path, space.git_dir, log)
                attempt = await self._attempt_on(place, started)
                space.passed = attempt.ran.code == 0
                return attempt
        except (SetupFailedError, CodeFactoryError) as failed:
            await self._logs.write(log, f"{failed}\n")
            judged = Judged(head=row.commit, tree="", tree_id=row.tree_id)
            return await self._attempt_of(judged, -1, log, slept=False)

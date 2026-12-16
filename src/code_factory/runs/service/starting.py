"""Starting a run: guards, the claim, the checks, the tree, the row, the process."""

import asyncio
import logging
import secrets
from copy import copy
from pathlib import Path

import anyio

from code_factory.platform.db.ticket_lifecycle import ARCHIVED
from code_factory.platform.errors import (
    BadRequestError,
    CodeFactoryError,
    ConflictError,
    StaleDispatchError,
    UnavailableError,
)
from code_factory.runs.adapters.processes import Target
from code_factory.runs.models import (
    PERMISSION_MODES,
    Repair,
    Run,
    Started,
    StartOptions,
)
from code_factory.runs.ports import Given, LaunchPlan, TicketFacts, Tree
from code_factory.runs.repository import HaltRepository, RunEnd, RunRepository
from code_factory.runs.rules import budget as budget_rules
from code_factory.runs.rules.budget import Spent
from code_factory.runs.service.reading import Reading
from code_factory.runs.service.start_attempt import StartAttempt, recovery_handoff

logger = logging.getLogger(__name__)

HALTED = "agents are stopped; resume them on the board or with code-factory resume"
ALREADY_RUNNING = "an agent is already running on this ticket"
NO_SPLIT_PROMPT = "a split run starts only from code-factory split, which gives its prompt"
SETTINGS_CHANGED = (
    "the run's settings changed while the start waited on its model's server; start it again"
)
STAGES_WITH_NO_AGENT = ("merged",)
TOKEN_GRACE_S = 300
START_BEAT_S = 10.0
UNKNOWN = -1


def blocked_refusal(waiting: tuple[str, ...]) -> str | None:
    """Why a ticket waiting on unfinished blockers cannot start an agent."""
    if not waiting:
        return None
    verb = "which is" if len(waiting) == 1 else "which are"
    return f"blocked by {', '.join(waiting)}, {verb} not done"


class Starting(Reading):
    """The start of a run."""

    async def _halted(self) -> bool:
        async with self._uow() as session:
            return await HaltRepository(session).halted() is not None

    def _check_ask(self, facts: TicketFacts, stage: str, options: StartOptions) -> None:
        if facts.archived:
            raise ConflictError(ARCHIVED)
        if options.permissions not in PERMISSION_MODES:
            msg = "unknown permission mode"
            raise BadRequestError(msg)
        if stage == "split" and options.prompt is None:
            raise ConflictError(NO_SPLIT_PROMPT)
        if stage in STAGES_WITH_NO_AGENT:
            msg = f"nothing for an agent to do at {stage}"
            raise ConflictError(msg)
        if (why := blocked_refusal(facts.blockers)) is not None:
            raise ConflictError(why)

    async def _settled_given(self, claimed_agent: str, stage: str) -> Given:
        agents = self._ports.agents
        given = await agents.given(claimed_agent, stage)
        if given.refusal is not None:
            raise ConflictError(given.refusal)
        await agents.probe(given)  # no lock and no transaction is held while the server answers
        again = await agents.given(claimed_agent, stage)
        if again.fingerprint != given.fingerprint:
            raise StaleDispatchError(SETTINGS_CHANGED)
        return given

    async def start_refusal(self, ticket_id: str, stage: str | None = None) -> str | None:
        """Why a start would be refused, `None` when it would not; read only."""
        facts = await self._ports.tickets.facts(ticket_id)
        if facts.archived:
            return ARCHIVED
        if await self._halted():
            return HALTED
        if (why := blocked_refusal(facts.blockers)) is not None:
            return why
        async with self._uow() as session:
            held = await RunRepository(session).for_ticket(facts.number)
        if any(run.exit_code is None for run in held):
            return ALREADY_RUNNING
        settings = await self._ports.config.settings(facts.repository)
        target = stage or facts.column
        count = (
            budget_rules.attempt_count(facts.parallel, settings.attempts)
            if target == "build"
            else 1
        )
        allowance = budget_rules.ticket_allowance(held, settings.ticket_limits, target, count)
        return allowance.refusal or await self._ports.teams.start_refusal(
            ticket_id, target, settings
        )

    async def repair_refusal(self, ticket_id: str, repair: Repair) -> str:
        """Why a scheduler repair waits, recording a halt at the cap."""
        try:
            await self._ports.flow.admit_repair(ticket_id, repair)
        except (ConflictError, UnavailableError) as error:
            return str(error)
        return ""

    async def _prepare_build(self, begin: StartAttempt, ticket_id: str, stage: str | None) -> None:
        facts = begin.facts
        if begin.stage == "build" and await self._ports.flow.prepare_build(facts.id):
            if await self._halted():
                raise ConflictError(HALTED)
            facts = await self._ports.tickets.facts(ticket_id)
            if stage is None and facts.column != begin.stage:
                msg = "the ticket changed stage while its spec checks ran; start it again"
                raise ConflictError(msg)
            self._check_ask(facts, begin.stage, begin.options)
            begin.facts = facts

    async def start(
        self,
        ticket_id: str,
        *,
        stage: str | None = None,
        agent: str | None = None,  # noqa: ARG002  # the claim picks the agent
        options: StartOptions | None = None,
    ) -> Started:
        """Start a run of the ticket; the refusal is a sentence (`ConflictError`).

        A claim is taken first and given back on any failure after it. A failure after the row
        exists ends the row (-1) with the reason, revokes its token and leaves no process.
        """
        facts = await self._ports.tickets.facts(ticket_id)
        begin = StartAttempt(facts, stage or facts.column, options or StartOptions())
        if await self._halted():
            raise ConflictError(HALTED)
        self._check_ask(facts, begin.stage, begin.options)
        if (repair := begin.options.repair) is not None:
            if begin.stage != "build" or begin.options.attempt != 0:
                raise BadRequestError("a repair needs one Build run on the ticket branch")
            await self._ports.flow.admit_repair(facts.id, repair)
        await self._prepare_build(begin, ticket_id, stage)
        facts = begin.facts
        begin.settings = await self._ports.config.settings(facts.repository)
        claimed = await self._ports.teams.claim_for_run(
            ticket_id, begin.stage, begin.settings, retry_run=begin.options.retry_run
        )
        if repair is None:
            begin.count = budget_rules.attempt_count(facts.parallel, begin.settings.attempts)
        begin.lease_id = claimed.lease_id
        if claimed.lease_id is None:
            return Started(runs=await self._start_attempts(begin, claimed.agent))
        with anyio.CancelScope() as preparing:
            beat = asyncio.create_task(self._keep_start(ticket_id, claimed.lease_id, preparing))
            try:
                return Started(runs=await self._start_attempts(begin, claimed.agent))
            finally:
                beat.cancel()
                with anyio.CancelScope(shield=True):
                    await asyncio.gather(beat, return_exceptions=True)
        raise StaleDispatchError("the ticket's starting claim changed")

    async def _keep_start(
        self, ticket_id: str, lease_id: int, preparing: anyio.CancelScope
    ) -> None:
        """Refresh the starting claim until its run is attached, or cancel a displaced start."""
        try:
            while True:
                await asyncio.sleep(START_BEAT_S)
                if not await self._ports.teams.beat_start(ticket_id, lease_id):
                    break
        except Exception:
            logger.exception("could not refresh the starting claim of %s", ticket_id)
        preparing.cancel()

    async def _start_attempts(self, first: StartAttempt, agent: str) -> list[Run]:
        """One run, or a build's parallel attempts one after the other under the one claim.

        A failure ends that run and its process; the claim goes back only when no run holds it.
        """
        options = first.options
        parallel = first.stage == "build" and options.attempt == 0 and first.count > 1
        attempts = range(1, first.count + 1) if parallel else [options.attempt]
        runs: list[Run] = []
        for attempt in attempts:
            begin = copy(first)
            begin.options = options.model_copy(update={"attempt": attempt})
            try:
                if not runs:
                    await begin.prepare_history(self._uow, len(attempts))
                    first.ticket_timeout = begin.ticket_timeout
                    first.empty_build_head = begin.empty_build_head
                await self._begin(begin, agent)
                runs.append(await self._launch(begin))
            except BaseException as failure:
                with anyio.CancelScope(shield=True):
                    await self._abandon(begin, failure, release_claim=not runs)
                raise
            first.given = begin.given  # one probe for every attempt
        return runs

    async def _begin(self, begin: StartAttempt, agent: str) -> None:
        facts, options = begin.facts, begin.options
        given = begin.given = begin.given or await self._settled_given(agent, begin.stage)
        remaining = budget_rules.remaining_budget(
            await self.scopes(facts, begin.settings), options.attempt, begin.count
        )
        if isinstance(remaining, Spent):
            raise ConflictError(remaining.note)
        begin.remaining = remaining
        if (refusal := self._ports.agents.launch_refusal(given)) is not None:
            raise UnavailableError(refusal)
        trees = self._ports.trees
        if begin.stage == "spec":
            begin.tree = await trees.start(
                facts.repository, facts.id, options.attempt, declare_branch=False
            )
        elif options.expected_head:
            begin.tree = await trees.start(
                facts.repository, facts.id, options.attempt, review_head=options.expected_head
            )
        else:
            begin.tree = await trees.start(facts.repository, facts.id, options.attempt)
        tree = begin.tree
        head = await self._ports.trees.head(tree)
        if options.repair is not None and options.repair.head != head:
            raise StaleDispatchError("the repair head changed before the Build run could start")
        if options.expected_head and options.expected_head != head:
            raise StaleDispatchError("the review head changed before the retry could start")
        if begin.stage == "build":
            await self._ports.flow.verify_build(facts.id, head)
        guidance = await self._ports.flow.blueprint_guidance(facts.id, begin.stage, head)
        begin.diagnostic_retry = bool(head and head == begin.empty_build_head)
        nudge = await self._launch_nudge(begin, tree)
        begin.nudge = "\n\n".join(filter(None, (guidance, nudge))) or None
        run_id = secrets.token_hex(6)
        now = self._clock()
        run = Run(
            factory_id=self._factory_id,
            id=run_id,
            ticket_id=facts.number,
            ticket_key=facts.id,
            repository=facts.repository,
            branch=tree.branch,
            worktree=str(tree.path),
            log=str(self.log_path(run_id)),
            stage=begin.stage,
            started_at=now,
            awake_started_at=now,
            looping=options.looping,
            permissions=options.permissions,
            iteration=options.iteration,
            attempt=options.attempt,
            agent=given.agent,
            model=given.model,
            connection=given.connection,
            head=head,
        )
        async with self._uow() as session:
            await RunRepository(session).insert(run)
        begin.run = run

    async def _launch_nudge(self, begin: StartAttempt, tree: Tree) -> str | None:
        repair = begin.options.repair
        if begin.options.retry_run or begin.diagnostic_retry:
            handoff = recovery_handoff(begin.stage, diagnostic=begin.diagnostic_retry)
            return "\n\n".join(filter(None, (begin.options.nudge, handoff)))
        if repair is None:
            return begin.options.nudge
        if repair.reason == "conflict":
            base = await self._ports.trees.repair_base(
                begin.facts.repository, tree, repair.base_branch
            )
            return f"{repair.task} Merge the prepared target commit {base} into this branch."
        return repair.task

    async def _launch(self, begin: StartAttempt) -> Run:
        run, tree, given = begin.made()
        facts = begin.facts
        digest = await self._ports.memory.deliver(run.id, facts, run.stage)
        limit = given.max_seconds or begin.settings.run_timeout_s
        if begin.ticket_timeout is not None:
            limit = min(limit, begin.ticket_timeout)
        token = await self._ports.tokens.issue(
            run.id, facts.id, run.stage, run.repository, limit + TOKEN_GRACE_S
        )
        plan = LaunchPlan(
            run_id=run.id,
            stage=run.stage,
            ticket=facts,
            tree=tree,
            given=given,
            permissions=run.permissions,
            remaining=begin.remaining,
            exit_file=self.exit_path(run.id),
            log=Path(run.log),
            prompt=begin.options.prompt,
            nudge=begin.nudge,
            looping=run.looping,
            iteration=run.iteration,
            timeout_s=limit,
            lifetime_s=limit + TOKEN_GRACE_S,
            token=token,
        )
        launch = await self._ports.agents.launch(plan)
        async with self._start_slots:
            if (repair := begin.options.repair) is not None:
                begin.reserving_repair = True
                await self._ports.flow.admit_repair(facts.id, repair, run.id)
            await self._ports.teams.attach_run(facts.id, run.id, lease_id=begin.lease_id)
            begin.attached = True
            begin.spawned = await self._registry.spawn(
                launch.argv, env=launch.env, cwd=tree.path, log=Path(run.log)
            )
        spawned = begin.spawned
        async with self._uow() as session:
            repo = RunRepository(session)
            if not await repo.set_pid(run.id, spawned.pid, spawned.started_at):
                raise ConflictError(HALTED)  # a halt ended the row while the process started
            await repo.change(run.id, instructions=launch.digest, memory_digest=digest)
        await self._ports.tickets.record_event(
            facts.id,
            "run.started",
            run.id,
            {
                "run": run.id,
                "stage": run.stage,
                "agent": run.agent,
                "model": run.model,
                "harness": given.runtime,
                **(
                    {
                        "prompt_bytes": launch.prompt_bytes,
                        "template_version": launch.template_version,
                    }
                    if launch.prompt_bytes is not None
                    else {}
                ),
                **({"skills": launch.skills.model_dump(mode="json")} if launch.skills else {}),
                "head": run.head,
                **(
                    {"hosted_digest": repair.hosted_digest}
                    if (repair := begin.options.repair) and repair.hosted_digest
                    else {}
                ),
                **({"recovery_strategy": "diagnose"} if begin.diagnostic_retry else {}),
                **({"retry_of": begin.options.retry_run} if begin.options.retry_run else {}),
            },
            self._clock(),
        )
        async with self._uow() as session:
            started = await RunRepository(session).get(run.id)
        assert started is not None  # noqa: S101  # inserted above in this call
        return started

    async def _abandon(
        self, begin: StartAttempt, failure: BaseException, *, release_claim: bool = True
    ) -> None:
        """Undo what a failed start made: the process, the row, the token, the tree and the claim.

        A tree the start found stays, with the work it holds; so does a branch the ticket had.
        """
        run = begin.run
        if run is not None:
            if begin.spawned is not None:
                target = Target(begin.spawned.pid, begin.spawned.started_at, self.exit_path(run.id))
                await self._registry.stop(target)
                self._registry.end_leftovers(target)
            elif begin.reserving_repair:
                await self._ports.flow.release_repair(run.ticket_key, run.id)
            # An attached run holds its claim only until we mark it ended.
            if begin.attached:
                await begin.remove_made(self._ports)
            async with self._uow() as session:
                await RunRepository(session).end(
                    run.id,
                    RunEnd(exit_code=UNKNOWN, ended_at=self._clock(), halted=_reason(failure)),
                )
            try:
                await self._ports.tokens.revoke(run.id)
            except CodeFactoryError, OSError:
                logger.exception("token revocation for %s will retry during settlement", run.id)
        if not begin.attached:
            await begin.remove_made(self._ports)
        if release_claim:
            under = run.id if run is not None and begin.attached else None
            await self._ports.teams.end_claim(begin.facts.id, under, lease_id=begin.lease_id)


def _reason(failure: BaseException) -> str:
    return str(failure) or type(failure).__name__

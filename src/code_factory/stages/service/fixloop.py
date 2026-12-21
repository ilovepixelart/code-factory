"""The board's checks on a head and the fix loop: attempts, rounds, halts and the agent's task."""

from collections.abc import Callable, Sequence
from datetime import datetime

from anyio.to_thread import run_sync

from code_factory.platform.errors import BadRequestError
from code_factory.platform.text import masked
from code_factory.stages import rules
from code_factory.stages.models import (
    ChecksState,
    FixLedger,
    FlakyReading,
    PullView,
    RoundDecision,
)
from code_factory.stages.ports import LogReader
from code_factory.stages.repository import StageRepository
from code_factory.stages.rules.recovery import (
    REPEAT_LIMIT,
    consecutive_logs,
    failed_check,
    prior_failure,
    strategy,
)
from code_factory.stages.service.base import StageBase

REASONS = ("ci", "review", "conflict")


class FixLoop(StageBase):
    """The board's checks on a head, and the fix loop's records kept under the ticket's lock."""

    _log_reader: LogReader | None = None

    async def repair_requests(self, tickets: Sequence[str]) -> dict[str, list[float]]:
        """Recorded repair requests as epoch seconds for the named tickets."""
        numbers = await self._numbers(tickets)
        result: dict[str, list[float]] = {ticket: [] for ticket in numbers.values()}
        if numbers:
            async with self._uow() as session:
                for number, at in await StageRepository(session).repair_requests(list(numbers)):
                    result[numbers[number]].append(at.timestamp())
        return result

    def bind_log_reader(self, reader: LogReader) -> None:
        """Let `checks_task` quote the log a `checks` record names; the checks module calls this."""
        self._log_reader = reader

    async def checks_state(
        self, ticket: str, head: str, now: datetime | None = None
    ) -> ChecksState:
        """What the board's checks on `head` say: their code, whether settled, the retry due."""
        records = await self._records(ticket)
        found = rules.own_checks(records, head)
        return ChecksState(
            exit_code=None if found is None else found[1],
            settled=rules.settled(records, head),
            rerun_pending=rules.rerun_pending(records, head),
            container_retry_due=rules.container_retry_due(records, head, now or self._clock()),
            failed_steps=[] if found is None else rules.failed_steps(found[0]),
        )

    async def flaky(self, ticket: str, tree: str) -> FlakyReading | None:
        """The failure that makes a pass on `tree` flaky and the sentence that files it."""
        records = await self._records(ticket)
        failed = rules.flaky_failure(records, tree)
        if failed is None:
            return None
        return FlakyReading(log=failed, reason=rules.flaky_reason(records, ticket, tree, failed))

    async def begin_fix_round(  # noqa: PLR0913  # the head and what it was wanted for, all named
        self,
        ticket: str,
        head: str,
        reason: str,
        *,
        review: str = "",
        run_id: str | None = None,
        can_start: bool = True,
        now: datetime | None = None,
    ) -> RoundDecision:
        """Decide whether the head gets a fix round, in one transaction under the ticket's lock.

        `given` when the round exists (one per failed head, one per review stamp), else `halted`
        (recorded once) when the ticket already has `[agents] fix_rounds` rounds, else `waiting`
        when no run can start (nothing recorded), else the round is recorded and `started`.
        """
        if reason not in REASONS or not head:
            raise BadRequestError(f"a fix round needs a head and a reason of {', '.join(REASONS)}")
        found = await self._ports.tickets.get(ticket)
        cap = (await self._agents(found.repository)).fix_rounds
        at = now or self._clock()
        async with self._uow() as session:
            store = StageRepository(session)
            await store.lock(found.number)
            rounds = await store.rounds_of(found.number)
            given = rules.round_given(rounds, PullView(head=head, reviewed=review), reason)
            outcome = rules.decide_round(len(rounds), cap, can_start=can_start, given=given)
            if outcome == "halted":
                await store.add_halt(found.number, head, reason, len(rounds), at)
            if outcome == "started":
                await store.add_round(
                    found.number, head, reason, review=review, run_id=run_id or "", now=at
                )
        return RoundDecision(outcome=outcome, rounds=len(rounds) + (outcome == "started"))

    async def release_fix_round(self, ticket: str, run_id: str) -> None:
        """Return the round belonging to this run if the repair process never launched."""
        if not run_id:
            raise BadRequestError("a fix round release needs a run ID")
        number = await self._number(ticket)
        async with self._uow() as session:
            store = StageRepository(session)
            await store.lock(number)
            await store.remove_unlaunched_round(number, run_id)

    async def round_given(self, ticket: str, pull: PullView, reason: str) -> bool:
        """Whether a fix round for `reason` was given for what sends `pull` back."""
        number = await self._number(ticket)
        async with self._uow() as session:
            rounds = await StageRepository(session).rounds_of(number)
        return rules.round_given(rounds, pull, reason)

    async def rounds_out(self, ticket: str, pull: PullView) -> str | None:
        """What the owner is told once the rounds ran out on the pull request's head."""
        number = await self._number(ticket)
        async with self._uow() as session:
            halts = await StageRepository(session).halts_of(number)
        return rules.rounds_out(halts, await self._records(ticket), pull)

    async def halted_at(self, ticket: str, head: str) -> datetime | None:
        """When the ticket's fix rounds last ran out on `head`."""
        number = await self._number(ticket)
        async with self._uow() as session:
            halts = await StageRepository(session).halts_of(number)
        return rules.halted_at(halts, head)

    async def note_waits_on_main(self, ticket: str, head: str, step: str, main_commit: str) -> None:
        """Record the step `head` fails on that main fails too; the latest write wins."""
        number = await self._number(ticket)
        async with self._uow() as session:
            await StageRepository(session).set_wait(number, head, step, main_commit, self._clock())

    async def waits_on_main(self, ticket: str, head: str) -> str | None:
        """`Fails on main too at <step>` while the head waits for main; `None` without a wait."""
        number = await self._number(ticket)
        async with self._uow() as session:
            waits = await StageRepository(session).waits_of(number)
        step = next((w.step for w in waits if w.head == head), None)
        return None if step is None else rules.waits_on_main(step)

    async def hosted_strategy(self, ticket: str, head: str, digest: str) -> str:
        """Require the preceding repair launch and its round to agree on the failed head."""
        records = await self._records(ticket)
        launch = next(
            (
                r
                for r in reversed(records)
                if r.kind == "run.started" and r.text("stage") == "build"
            ),
            None,
        )
        if (
            not digest
            or not launch
            or launch.text("hosted_digest") != digest
            or launch.text("head") == head
        ):
            return ""
        rounds = (await self.ledger(ticket)).rounds
        if (
            not rounds
            or rounds[-1].reason != "ci"
            or not rounds[-1].run_id
            or rounds[-1].run_id != launch.text("run")
            or rounds[-1].head != launch.text("head")
        ):
            return ""
        return (
            "The same hosted CI diagnostics survived the preceding repair. Inspect that diff, "
            "reproduce the failure and test a different hypothesis. If the expected behavior is "
            "ambiguous, ask the owner with ask_question before changing it."
        )

    async def repeated_ci_hold(self, ticket: str, head: str, count: int) -> str:
        """Stop before spending another round on unchanged local failure evidence."""
        reader = self._log_reader
        if reader is None or count < REPEAT_LIMIT:
            return ""
        records = await self._records(ticket)
        found = rules.own_checks(records, head, include_fast=True)
        if found is None or not failed_check(found[0]):
            return ""
        number = await self._number(ticket)
        async with self._uow() as session:
            rounds = await StageRepository(session).rounds_of(number)
        paths = consecutive_logs(records, found[0], rounds)
        if not paths:
            return ""
        signature = None
        for path in paths:
            reading = await run_sync(rules.read_log, await reader.read(path) or "")
            evidence = (reading.failing_tests, reading.failing_lines)
            if not reading.failing_tests or (signature is not None and signature != evidence):
                return ""
            signature = evidence
        return (
            f"CI paused after two repairs on {head[:12]}. The same tests and diagnostics "
            "failed on three commits. Inspect the check log and make a manual fix or rerun checks."
        )

    async def checks_task(
        self, ticket: str, head: str, *, quote: Callable[[str], str] = str
    ) -> str | None:
        """What the ticket's agent is told when the board's checks failed on `head`.

        From the latest `checks` record of the head: its failed steps and the failing lines of its
        log, masked. The dispatcher quotes those facts separately from the board's advice.
        """
        records = await self._records(ticket)
        found = rules.own_checks(records, head, include_fast=True)
        if found is None or not failed_check(found[0]):
            return None
        check, code = found
        log = check.text("log")
        reader = self._log_reader
        text = await reader.read(log) if reader and log else None
        current = await run_sync(rules.read_log, text or "")
        prior = prior_failure(records, check) if current.failing_tests else ""
        old = await reader.read(prior) if reader and prior and prior != log else None
        advice = strategy(current, await run_sync(rules.read_log, old) if old is not None else None)
        task = await run_sync(
            rules.checks_task, head, code, rules.failed_steps(check), current.failing_lines, masked
        )
        evidence = quote(task)
        return f"{evidence}\n{advice}" if advice else evidence

    async def ledger(self, ticket: str) -> FixLedger:
        """The ticket's fix rounds, halts, waits and review verdicts."""
        number = await self._number(ticket)
        async with self._uow() as session:
            store = StageRepository(session)
            return FixLedger(
                rounds=await store.rounds_of(number),
                halts=await store.halts_of(number),
                waits=await store.waits_of(number),
                verdicts=await store.verdicts_of(number),
            )

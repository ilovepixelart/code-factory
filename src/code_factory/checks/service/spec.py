"""Run an owner-configured expected-failure verifier before Build starts."""

import asyncio
import hashlib
import json
import logging
import shlex
import time
from typing import cast

from code_factory.checks.adapters.environment import base_environment
from code_factory.checks.adapters.spec import publish_receipt, publish_request
from code_factory.checks.models import Scope
from code_factory.checks.rules.spec import receipt_files, verifier_args
from code_factory.checks.service.base import SPEC_RECEIPT_BYTES
from code_factory.checks.service.upkeep import UpkeepMixin
from code_factory.platform.contained import Work
from code_factory.platform.errors import (
    BadRequestError,
    CodeFactoryError,
    ConflictError,
    UnavailableError,
)
from code_factory.platform.programs import find_program
from code_factory.tickets.models import Ticket

VERIFY_TIMEOUT_S = 240
SPEC_RETRY_S = 60
logger = logging.getLogger(__name__)


def _receipt_line(log: str) -> str:
    possible = [line for line in log.splitlines() if line.lstrip().startswith("{")]
    if len(possible) == 1:
        return possible[0]
    msg = "the verifier must emit one single-line JSON receipt"
    raise ValueError(msg)


class SpecMixin(UpkeepMixin):
    """Expected failures requested from owner state gate agent launch."""

    async def register_spec(self, ticket_id: str) -> None:
        """Register an owner requirement before any installation can pick up the ticket."""
        ticket = await self._ticket(ticket_id)
        request, receipt = await self._owner_spec(ticket.id)
        if request is None and receipt is None:
            msg = f"provide a spec request or receipt for {ticket.id} before registering"
            raise ConflictError(msg)

    async def _spec_request(self, ticket_id: str) -> tuple[Ticket, str | None, str | None] | None:
        """A request is optional and can only be supplied from owner-controlled board state."""
        request, receipt = await self._owner_spec(ticket_id)
        if request is None and receipt is None:
            return None
        ticket = await self._ticket(ticket_id)
        if request is None:
            return ticket, None, receipt
        config = await self._config(ticket.repository)
        if not config.sandboxed:
            msg = "the spec checks require the agent sandbox; enable it and retry Build"
            raise ConflictError(msg)
        if config.commands[Scope.REACHED] is None:
            msg = "the spec checks require [checks] command to enforce the receipt at merge"
            raise ConflictError(msg)
        return ticket, request, receipt

    async def _prepare_blueprint(self, ticket_id: str) -> None:
        ticket = await self._ticket(ticket_id)
        if await self._blueprint(ticket) is None:
            return
        read = self._deps.git.read_text_below
        name = f"{ticket.id}.json"
        if (
            await read(self._spec_state, f"spec-lock-requests/{name}", SPEC_RECEIPT_BYTES)
            is not None
        ):
            return
        default = await read(
            self._spec_state, f"blueprint-requests/{ticket.repository}.json", SPEC_RECEIPT_BYTES
        )
        if default is None:
            msg = (
                f"register an owner expected-failure request for {ticket.id} or {ticket.repository}"
            )
            raise ConflictError(msg)
        try:
            verifier_args(default)
            await publish_request(self._spec_state, name, default)
        except ValueError, OSError:
            msg = f"cannot install the owner verifier request for {ticket.id}"
            raise ConflictError(msg) from None

    async def prepare_build(self, ticket_id: str) -> bool:
        """Prove expected failures without holding a short-lived agent claim."""
        await self._prepare_blueprint(ticket_id)
        requested = await self._spec_request(ticket_id)
        if requested is None:
            return False
        ticket, request, receipt = requested
        git = self._deps.git
        head = (
            (await git.branch_state(ticket.repository, ticket.branch)).tip if ticket.branch else ""
        )
        if not head:
            msg = f"commit the spec tests on {ticket_id}'s branch before starting Build"
            raise ConflictError(msg)
        if receipt is not None:
            await self._require_receipt(ticket, head, receipt)
            return False
        if request is None:
            return False
        expected = hashlib.sha256(request.encode()).hexdigest()
        if self._group is not None:
            self._queue_spec(ticket, head, request, expected)
            msg = f"the expected-failure checks for {ticket_id} are running"
            raise ConflictError(msg)
        await self._seal_requested(ticket, head, request, expected)
        return True

    def _queue_spec(self, ticket: Ticket, head: str, request: str, expected: str) -> None:
        """Admit one proof per ticket without letting it block the follower's queue pass."""
        group = self._group
        if group is None or self._draining:
            msg = "the checks supervisor is stopping; retry Build once it resumes"
            raise ConflictError(msg)
        if ticket.id in self._spec_tasks:
            return
        failed = self._spec_failures.pop(ticket.id, None)
        if failed is not None and failed[:2] == (head, expected) and failed[3] > time.monotonic():
            self._spec_failures[ticket.id] = failed
            raise ConflictError(failed[2])
        if len(self._spec_tasks) >= self._admission_limit:
            msg = f"the expected-failure checks for {ticket.id} are waiting for a runner"
            raise ConflictError(msg)
        self._spec_tasks[ticket.id] = group.create_task(
            self._supervised_spec(ticket, head, request, expected), name=f"spec-{ticket.id}"
        )

    async def _supervised_spec(
        self, ticket: Ticket, head: str, request: str, expected: str
    ) -> None:
        reason = ""
        try:
            await self._seal_requested(ticket, head, request, expected)
        except CodeFactoryError as error:
            reason = str(error)
        except Exception:
            reason = f"the expected-failure checks for {ticket.id} could not run"
            logger.exception("%s", reason)
        finally:
            if reason:
                self._spec_failures[ticket.id] = (
                    head,
                    expected,
                    reason,
                    time.monotonic() + SPEC_RETRY_S,
                )
            self._spec_tasks.pop(ticket.id, None)

    async def _seal_requested(self, ticket: Ticket, head: str, request: str, expected: str) -> None:
        await self._policy.refresh()
        command = await self._spec_command(request)
        async with self._slots:
            current, receipt = await self._owner_spec(ticket.id)
            if current != request:
                msg = f"the spec request for {ticket.id} changed during verification"
                raise ConflictError(msg)
            if receipt is not None:
                await self._require_receipt(ticket, head, receipt)
                return
            try:
                async with asyncio.timeout(VERIFY_TIMEOUT_S):
                    proof = await self._spec_proof(ticket.repository, ticket.id, head, command)
            except TimeoutError as error:
                msg = f"the expected-failure checks for {ticket.id} timed out"
                raise ConflictError(msg) from error
            proof["request_sha256"] = expected
            text = json.dumps(proof)
            if len(text.encode()) > SPEC_RECEIPT_BYTES:
                msg = f"the spec receipt for {ticket.id} exceeds {SPEC_RECEIPT_BYTES} bytes"
                raise ConflictError(msg)
            try:
                await publish_receipt(self._spec_state, f"{ticket.id}.json", text)
            except OSError as error:
                msg = f"the spec receipt for {ticket.id} could not be written in board state"
                raise UnavailableError(msg) from error

            await self._owner_spec(ticket.id)

    async def verify_build(self, ticket_id: str, head: str) -> None:
        """Check the newest request and the actual Build head after the claim was taken."""
        requested = await self._spec_request(ticket_id)
        if requested is not None:
            ticket, _, receipt = requested
            await self._require_receipt(ticket, head, receipt)

    async def _require_receipt(self, ticket: Ticket, head: str, receipt: str | None) -> None:
        if receipt is None:
            msg = f"the spec receipt for {ticket.id} is missing; retry Build"
            raise ConflictError(msg)
        refusal = await self._sealed_files_refusal(ticket.repository, ticket.id, head, receipt)
        if refusal is not None:
            raise ConflictError(refusal)

    async def _spec_command(self, request: str) -> str:
        path, args = verifier_args(request)
        program = await find_program(path.name, self._policy.places(), search_path=str(path.parent))
        if program is None:
            msg = "install the spec verifier outside the board and repositories, then retry Build"
            raise ConflictError(msg)
        return 'TMPDIR="$XDG_RUNTIME_DIR" ' + shlex.join([str(program), *args])

    async def _spec_proof(
        self, repository: str, ticket: str, head: str, command: str
    ) -> dict[str, object]:
        log = self._logs.path_for(repository, ticket, time.time_ns())
        env = await base_environment(self._policy.places())
        async with self._workspaces.snapshot(
            repository, head, ticket, setup=None, use_cache=False
        ) as work:
            before = await self._judge_tree.read(work.git_dir, work.path, env)
            if before.head != head or not before.tracked_clean:
                msg = f"the spec snapshot for {ticket} no longer matches its committed head"
                raise ConflictError(msg)
            code = await self._runner.run(
                Work.CHECKS,
                repository,
                command,
                work.path,
                log,
                VERIFY_TIMEOUT_S,
                require_sandbox=True,
            )
            if code != 0:
                msg = f"the expected-failure checks for {ticket} did not pass; see {log}"
                raise ConflictError(msg)
            after = await self._judge_tree.read(work.git_dir, work.path, env)
        if after.head != head or not after.tracked_clean:
            msg = f"the committed spec for {ticket} changed during the expected-failure checks"
            raise ConflictError(msg)
        git = self._deps.git
        try:
            output = await git.read_text_below(self._logs.folder, log.name, SPEC_RECEIPT_BYTES)
            text = _receipt_line(output or "")
            sealed, paths = receipt_files(text)
        except (BadRequestError, TypeError, ValueError) as error:
            msg = f"the spec verifier did not return a receipt for {ticket}; see {log}"
            raise ConflictError(msg) from error
        if sealed != head or await git.changed_files(repository, head, head, paths):
            msg = f"the spec receipt for {ticket} does not describe the committed snapshot"
            raise ConflictError(msg)
        return cast("dict[str, object]", json.loads(text))

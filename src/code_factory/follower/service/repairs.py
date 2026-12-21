"""Identify repairs on the current branch head from settled checks and open pull requests."""

import hashlib
import secrets
from collections.abc import Mapping
from collections.abc import Set as AbstractSet

from code_factory.agents.service import StartKit
from code_factory.checks.service import CheckService
from code_factory.delivery.models import PullView
from code_factory.delivery.service import DeliveryService
from code_factory.platform.errors import ConflictError
from code_factory.platform.services import Services
from code_factory.platform.text import masked
from code_factory.runs.models import Repair
from code_factory.stages.models import StageAssessment
from code_factory.stages.service import StageService


def repair_for(head: str, pull: PullView | None, *, check_failed: bool) -> Repair | None:
    """Prefer a known merge conflict, then failed checks on the same head."""
    if pull is not None and (pull.state != "open" or pull.head != head):
        pull = None
    if pull is not None and pull.conflict:
        return Repair(
            head=head,
            reason="conflict",
            task="Resolve the merge conflict with the pull request base. Commit the resolution.",
        )
    if check_failed or (pull is not None and (pull.other_ci or pull.ci) == "failed"):
        return Repair(
            head=head,
            reason="ci",
            task="Read the failing CI checks for this branch head, fix the cause, and commit it.",
        )
    return None


async def repairs_for(
    services: Services, assessed: Mapping[str, StageAssessment], running: AbstractSet[str]
) -> dict[str, Repair]:
    """Read check and pull evidence in batches for idle tickets that already have commits."""
    heads = {
        ticket: head
        for ticket, facts in assessed.items()
        if (head := facts.head or facts.observed_head)
        and facts.stage in {"build", "review"}
        and ticket not in running
    }
    if not heads:
        return {}
    ids = list(heads)
    checks = services.get(CheckService)
    active = await checks.running(ids)
    failed = await checks.repair_failures(heads)
    pulls = await services.get(DeliveryService).pulls(ids)
    return {
        ticket: repair
        for ticket, head in heads.items()
        if ticket not in active
        and (repair := repair_for(head, pulls.get(ticket), check_failed=ticket in failed))
        is not None
        and (assessed[ticket].head or repair.reason == "conflict")
    }


def hosted_digest(evidence: str) -> str:
    """Compare job names and concrete diagnostics across heads, excluding job URLs."""
    lines = evidence.splitlines()[1:]
    if not any(
        line.startswith("  ")
        and not line.startswith("  Failed step:")
        and line.strip()
        and "redacted" not in line.lower()
        and "exit code" not in line.lower()
        for line in lines
    ):
        return ""
    stable = [line.partition(": https://")[0] if line.startswith("- ") else line for line in lines]
    return hashlib.sha256("\n".join(stable).encode()).hexdigest()


def _evidence(title: str, text: str) -> str:
    """Treat both repository output and CI job descriptions as untrusted data."""
    return StartKit.evidence_block(
        title,
        "Verify these observations against the failing revision.",
        text.splitlines(),
        secrets.token_hex(16),
    )


async def current_repair(services: Services, ticket_id: str, planned: Repair) -> Repair:
    """Recheck evidence that could have changed while the ticket waited for its slot."""
    stages = services.get(StageService)
    facts = await stages.assess(ticket_id)
    current = (await repairs_for(services, {ticket_id: facts}, set())).get(ticket_id)
    if current is None or current.head != planned.head or current.reason != planned.reason:
        msg = "the repair evidence changed before the Build run could start"
        raise ConflictError(msg)
    delivery = services.get(DeliveryService)
    if current.reason == "conflict":
        base = await delivery.conflict_base(ticket_id, current.head)
        return current.model_copy(update={"base_branch": base})
    local = await stages.checks_task(
        ticket_id, current.head, quote=lambda text: _evidence("Local checks", text)
    )
    hosted = await delivery.failed_job_evidence(ticket_id, current.head) or ""
    digest = hosted_digest(hosted)
    advice = await stages.hosted_strategy(ticket_id, current.head, digest) if digest else ""
    remote = _evidence("Hosted checks", masked(hosted)) if hosted else ""
    task = "\n\n".join(filter(None, (current.task, local, advice, remote)))
    return current.model_copy(update={"task": task, "hosted_digest": digest})

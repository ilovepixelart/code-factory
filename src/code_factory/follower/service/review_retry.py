"""Dispatch reviews on verified commits and recover missing submissions."""

from collections.abc import Mapping

from code_factory.checks.service import CheckService
from code_factory.platform.errors import StaleDispatchError
from code_factory.platform.services import Services
from code_factory.runs.models import RunView
from code_factory.runs.service import RunService
from code_factory.stages.models import MissingReviewSubmissionError, StageAssessment
from code_factory.stages.service import StageService
from code_factory.tickets.models import ActivityEntry
from code_factory.tickets.service import ActivityService, TicketService

_EVENT = "run.handoff_refused"


def _missing_review(ticket: str, entry: ActivityEntry) -> str:
    run = entry.data.get("run")
    if entry.by != "board" or entry.data.get("stage") != "review" or not isinstance(run, str):
        return ""
    code = entry.data.get("code")
    if code == MissingReviewSubmissionError.code or (
        code is None and entry.data.get("reason") == str(MissingReviewSubmissionError(ticket, run))
    ):
        return run
    return ""


async def retry_reviews(
    services: Services,
    assessed: Mapping[str, StageAssessment],
    history: Mapping[str, list[RunView]],
    running: set[str],
) -> dict[str, str]:
    """The exact heads of idle Review tickets with one persisted missing submission."""
    candidates = {
        ticket: views[0].id
        for ticket, views in history.items()
        if (
            views
            and ticket not in running
            and (facts := assessed.get(ticket)) is not None
            and facts.stage == "review"
            and facts.head
            and views[0].stage == "review"
            and views[0].state == "finished"
        )
    }
    if not candidates:
        return {}
    entries = await services.get(ActivityService).selected_entries(
        list(candidates), kinds=frozenset({_EVENT}), newest=0
    )
    missing = {
        ticket: {run for entry in events if (run := _missing_review(ticket, entry))}
        for ticket, events in entries.items()
    }
    refs = {
        run
        for ticket, latest in candidates.items()
        if latest in missing.get(ticket, ())
        for run in missing[ticket]
    }
    if not refs:
        return {}
    runs = await services.get(RunService).runs_by_ids(sorted(refs))
    by_id = {run.id: run for run in runs if run.stage == "review" and run.settled_at is not None}
    stages = services.get(StageService)
    retry = {}
    for ticket, latest in candidates.items():
        head = assessed[ticket].head
        if (last := by_id.get(latest)) is None or (last.ticket_key, last.head) != (ticket, head):
            continue
        attempts = [
            run
            for ref in missing[ticket]
            if (run := by_id.get(ref)) is not None and (run.ticket_key, run.head) == (ticket, head)
        ]
        if len(attempts) == 1 and not any(
            verdict.head == head for verdict in await stages.review_verdicts(ticket)
        ):
            retry[ticket] = head
    return retry


async def require_checked_head(
    services: Services, ticket_id: str, head: str, *, retry: bool = False
) -> None:
    """Wait for the configured gate on the exact commit before scheduled review."""
    if retry:
        verdicts = await services.get(StageService).review_verdicts(ticket_id)
        if any(item.head == head for item in verdicts):
            raise StaleDispatchError("a review was already submitted for this commit")
    ticket = await services.get(TicketService).get(ticket_id)
    checks = services.get(CheckService)
    if await checks.configured(ticket.repository):
        verdict = await checks.verdict(ticket.repository, ticket_id, head)
        if verdict == "missing":
            await checks.queue_head(ticket_id, head, review_fix=True)
        if verdict != "passed":
            msg = f"Review waits for required checks on {head[:12]} ({verdict})"
            raise StaleDispatchError(msg)
    if ticket.pull_request is None:
        # Shipping can be enabled between local assessment and automatic dispatch.
        # Keep explicit Review pins, but require fresh evidence for a derived local review.
        current = (await services.get(StageService).assess_tickets([ticket]))[ticket_id]
        if current.stage != "review" or current.head != head:
            raise StaleDispatchError("Review waits for publication or a current local review head")

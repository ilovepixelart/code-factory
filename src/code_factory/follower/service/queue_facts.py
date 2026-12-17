"""Batch facts used to project tickets and their run history onto queue cards."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from code_factory.follower.rules import failure_streak
from code_factory.runs.models import BUILD_UNVERIFIED_CODE, Repair, RunView
from code_factory.stages.models import StageAssessment
from code_factory.tickets.models import Ticket


def run_history(views: list[RunView]) -> tuple[int, datetime | None, datetime | None]:
    """Of a ticket's runs, newest first: the failures in a row, the last end and its limit."""
    ended = next((v for v in views if v.state != "running"), None)
    if ended is None:
        return 0, None, None
    return failure_streak([v.state for v in views]), ended.ended_at, ended.limited_until


def retry_source(stage: str, views: list[RunView], review_retry: str, repair: Repair | None) -> str:
    """Identify a handoff only for a run the existing scheduler already intends to retry."""
    if not views or repair is not None:
        return ""
    latest = views[0]
    if latest.stage != stage:
        return ""
    if stage == "review" and review_retry:
        return latest.id
    if stage == "build" and latest.state == "failed" and latest.exit_code == BUILD_UNVERIFIED_CODE:
        return latest.id
    return ""


def pinned_spec(ticket: Ticket, facts: StageAssessment | None, views: list[RunView]) -> bool:
    """Whether the latest ended run finished Spec on the ticket branch."""
    if not facts or facts.declared != "spec" or not ticket.branch:
        return False
    ended = next((v for v in views if v.state != "running"), None)
    return bool(ended and ended.stage == "spec" and ended.state == "finished")


@dataclass
class QueueFacts:
    """Facts and per-repository settings shared across one queue pass."""

    assessed: Mapping[str, StageAssessment]
    history: dict[str, list[RunView]]
    landed: set[str]
    running: set[str]
    intake_holds: dict[str, list[str]]
    unanswered: dict[str, int]
    review_retries: dict[str, str]
    repairs: dict[str, Repair]
    known: dict[str, bool] = field(default_factory=dict)
    roles: dict[str, list[str]] = field(default_factory=dict)

    def pinned(self, ticket: Ticket) -> bool:
        """Whether the current pass has a finished Spec pinned to the ticket branch."""
        return pinned_spec(ticket, self.assessed.get(ticket.id), self.history.get(ticket.id, []))

    def unchanged_builds(self, stalled: Mapping[str, str]) -> set[str]:
        """Only pause when the observer still sees the commit of the empty Build streak."""
        return {
            key
            for key, head in stalled.items()
            if (facts := self.assessed.get(key)) and facts.observed_head == head
        }

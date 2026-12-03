"""Batch facts used to project tickets and their run history onto queue cards."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from code_factory.follower.rules import failure_streak
from code_factory.runs.models import Repair, RunView
from code_factory.stages.models import StageAssessment
from code_factory.tickets.models import Ticket


def run_history(views: list[RunView]) -> tuple[int, datetime | None, datetime | None]:
    """Of a ticket's runs, newest first: the failures in a row, the last end and its limit."""
    ended = next((v for v in views if v.state != "running"), None)
    if ended is None:
        return 0, None, None
    return failure_streak([v.state for v in views]), ended.ended_at, ended.limited_until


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

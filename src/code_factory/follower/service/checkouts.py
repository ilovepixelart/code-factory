"""Local retry limits for checkout problems that happen before a run exists."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from code_factory.follower.models import Card, Planned
from code_factory.follower.rules.queue import FAILURES_CAP, NOT_STARTED, ready
from code_factory.platform.text import masked_summary


def _identity(card: Card) -> tuple[str, str, datetime | None, str, str, str]:
    return (
        card.repository,
        card.run_stage or card.stage,
        card.last_end,
        card.review_head,
        card.retry_run,
        card.repair.head if card.repair else "",
    )


@dataclass(frozen=True)
class _Hold:
    identity: tuple[str, str, datetime | None, str, str, str]
    failures: int
    retry: datetime | None
    decision: Planned


class CheckoutRetries:
    """Only the scheduler waits. A manual start uses the run service directly."""

    def __init__(self) -> None:
        self._holds: dict[str, _Hold] = {}

    def reconcile(self, cards: Sequence[Card]) -> None:
        """Drop a hold when the ticket leaves the queue or the intended run changes."""
        if self._holds:
            self._holds = {
                card.id: hold
                for card in cards
                if (hold := self._holds.get(card.id))
                and ready(card)
                and hold.identity == _identity(card)
            }

    def wait(self, ticket: str, now: datetime) -> Planned | None:
        """Return the same explanation until the retry becomes due."""
        hold = self._holds.get(ticket)
        if hold and (hold.retry is None or now < hold.retry):
            return hold.decision
        return None

    def started(self, ticket: str) -> None:
        """Clear the streak as soon as dispatch succeeds."""
        self._holds.pop(ticket, None)

    def failed(self, card: Card, now: datetime, reason: str) -> Planned:
        """Schedule a bounded retry and give the owner the underlying reason."""
        previous = self._holds.get(card.id)
        failures = previous.failures + 1 if previous else 1
        retry = None
        action = "start by hand after fixing the checkout"
        if failures < FAILURES_CAP:
            retry = now.astimezone(UTC) + timedelta(minutes=2 ** (failures - 1))
            action = f"next automatic try at {retry:%H:%M:%S} UTC"
        decision = Planned(
            id=card.id,
            requires_owner=True,
            reason=f"{NOT_STARTED}{masked_summary(reason)} ({failures}/{FAILURES_CAP}, {action})",
        )
        self._holds[card.id] = _Hold(_identity(card), failures, retry, decision)
        return decision

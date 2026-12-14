"""The parts of a card that derive from other modules' records."""

from pathlib import PurePosixPath
from typing import Any

from code_factory.board.models import (
    ActivityRecord,
    CheckRecord,
    PullFacts,
    QueueNote,
    SessionFacts,
)

# A run killed by the system or never started says nothing about the code.
NO_VERDICT_CODES = frozenset({137, -1})
_WORKTREES = (".code-factory", "worktrees")
_HIDDEN_EVENTS = frozenset({"branch_pushed", "merged_pull_request"})
_FAILURES = frozenset({"ship_failed", "merge_failed"})


def latest_check(
    records: list[CheckRecord], head: str, pull: PullFacts | None
) -> dict[str, Any] | None:
    """The newest check that judged `head` (any commit without a head), or None.

    `records` are oldest first. An open pull whose own check is pending shows none.
    """
    if pull is not None and pull.state == "open" and pull.own_pending:
        return None
    for record in reversed(records):
        if (head and record.commit != head) or record.exit_code in NO_VERDICT_CODES:
            continue
        return {"passed": record.exit_code == 0, "commit": record.commit}
    return None


def _event_applies(record: ActivityRecord, pull: PullFacts | None, head: str) -> bool:
    match record.kind:
        case "merge_failed":
            return (
                pull is not None
                and record.text("url") == pull.url
                and bool(head)
                and record.text("head") == head
            )
        case "ship_failed":
            return record.text("head") == head if head else pull is None or not pull.url
        case "ship_started" | "ship_pushed":
            return pull is None and (
                not head or not record.text("head") or record.text("head") == head
            )
        case "pull_request" | "branch_pushed" | "merged_pull_request":
            return True
        case _:
            return False


def delivery_event(
    records: list[ActivityRecord], pull: PullFacts | None, head: str
) -> dict[str, Any] | None:
    """The newest record that says where delivery stands, as `{kind, at, retry_at}`.

    A push or a merge is the newest word on a card that needs no event, so it hides the card's.
    """
    for record in reversed(records):
        if not _event_applies(record, pull, head):
            continue
        if record.kind in _HIDDEN_EVENTS:
            return None
        retry = record.data.get("retry_at")
        event: dict[str, Any] = {
            "kind": record.kind,
            "at": record.at,
            "retry_at": float(retry) if isinstance(retry, int | float) else None,
        }
        # A failure says why, in the words it was recorded with, so the ticket can show it.
        if record.kind in _FAILURES:
            event["reason"] = record.text("reason")
        return event
    return None


def session_chips(
    sessions: list[SessionFacts], branches: dict[str, str], default_branch: str
) -> dict[str, list[dict[str, str]]]:
    """Match sessions to requested tickets once, preserving their input order on every card."""
    chips: dict[str, list[dict[str, str]]] = {ticket: [] for ticket in branches}
    if not sessions or not branches:
        return chips
    by_branch: dict[str, list[str]] = {}
    for ticket, branch in branches.items():
        if branch and branch != default_branch:
            by_branch.setdefault(branch, []).append(ticket)
    for session in sessions:
        matched = set(by_branch.get(session.branch, ()))
        parts = PurePosixPath(session.cwd).parts
        for i in range(2, len(parts)):
            if parts[i - 2 : i] == _WORKTREES and parts[i] in branches:
                matched.add(parts[i])
        for ticket in matched:
            chips[ticket].append({"session_id": session.session_id, "state": session.state})
    return chips


def queue_fields(
    decision: QueueNote | None, holder: str | None, overlap: str | None = None
) -> dict[str, str]:
    """`queue`, `overlap` and `holder`; a key with nothing to say is absent."""
    fields: dict[str, str] = {}
    if decision is not None:
        if decision.planned_at:
            fields["queue_decided_at"] = decision.planned_at
        reason = decision.note
        if decision.requires_owner and reason:
            fields["queue_reason"] = "requires_owner"
            fields["queue"] = reason
        elif decision.waiting_for_capacity:
            fields["queue_reason"] = "waiting_for_capacity"
            fields["queue"] = reason
        elif not reason and overlap is not None:
            fields["queue"] = "next"
            fields["overlap"] = overlap
        else:
            fields["queue"] = reason or "next"
    if holder is not None and holder != "":
        fields["holder"] = holder
    return fields


def merge_receipt(
    events: list[ActivityRecord], url: str, check: dict[str, Any] | None, reviewed: str
) -> dict[str, str]:
    """Commit identities supported by the ticket's check, review and delivery records."""
    receipt: dict[str, str] = {}
    if check is not None and check.get("passed"):
        receipt["checked"] = check["commit"]
    if reviewed:
        receipt["reviewed"] = reviewed
    for event in events:
        if event.text("url") != url:
            continue
        if event.kind == "merge_started" and event.text("by"):
            receipt["approved"] = event.text("head")
        if event.kind == "merged_pull_request":
            receipt["merged"] = event.text("head")
    return receipt

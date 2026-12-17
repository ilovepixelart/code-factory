"""Recognize repeated empty Builds from recorded facts alone."""

from collections.abc import Sequence
from itertools import pairwise

from code_factory.runs.models import BUILD_UNVERIFIED_CODE, Run

EMPTY_BUILD_LIMIT = 2
STALL_LIMIT = EMPTY_BUILD_LIMIT + 1


def empty_build(run: Run) -> bool:
    """Require positive evidence of no committed or pending work."""
    return (
        run.stage == "build"
        and run.exit_code == BUILD_UNVERIFIED_CODE
        and run.commits == []
        and not run.uncommitted
        and not run.halted
        and run.limited_until is None
        and run.ended_at is not None
        and run.started_at <= run.ended_at
        and run.settled_at is not None
        and not run.attempt
    )


def empty_build_head(history: Sequence[Run], retry: str) -> str:
    """Return the shared base of two serial empty attempts, newest first."""
    if not retry or len(history) < EMPTY_BUILD_LIMIT:
        return ""
    latest, prior = history[:EMPTY_BUILD_LIMIT]
    if latest.id != retry or not empty_build(latest) or not empty_build(prior):
        return ""
    if prior.ended_at is None or prior.ended_at > latest.started_at:
        return ""
    return latest.head if prior.head == latest.head else ""


def stalled_build_head(history: Sequence[Run]) -> str:
    """Three serial, settled empty Builds on the same base, newest first."""
    streak = history[:STALL_LIMIT]
    if len(streak) != STALL_LIMIT:
        return ""
    for newer, older in pairwise(streak):
        if not empty_build_head((newer, older), newer.id):
            return ""
        if older.settled_at is None or older.settled_at > newer.started_at:
            return ""
    return streak[0].head

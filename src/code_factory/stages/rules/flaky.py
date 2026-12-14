"""Which failure on a tree makes a pass there flaky, and the sentence that files it."""

from collections.abc import Sequence

from code_factory.stages.models import Record
from code_factory.stages.rules.checks import exit_code_of
from code_factory.stages.rules.logs import no_verdict


def _unclean(record: Record) -> bool:
    retried = record.data.get("retried")
    return record.data.get("log_unread") is True or (isinstance(retried, list) and bool(retried))


def flaky_failure(records: Sequence[Record], tree: str) -> str | None:
    """The log of the failure on `tree` that makes a pass there flaky; `None` when there is none.

    The first failure since the last `flaky` record that is neither a system kill nor excused by
    the machine sleeping, or the first pass that is not clean while no `flaky` record names the
    tree.
    """
    first = _first_failure(records, tree)
    return first.text("log") if first is not None else None


def _first_failure(records: Sequence[Record], tree: str, log: str | None = None) -> Record | None:
    first: Record | None = None
    tracked = False
    for record in records:
        if record.data.get("tree") != tree:
            continue
        if record.kind == "flaky":
            first = None
            tracked = True
        elif (
            first is None
            and record.kind == "checks"
            and (log is None or record.text("log") == log)
            and _counts(record, tracked=tracked)
        ):
            first = record
    return first


def _counts(record: Record, *, tracked: bool) -> bool:
    """Whether the checks run `record` counts toward a flaky pass; `tracked` once one is filed."""
    if record.data.get("outcome") in {"killed", "infrastructure"} or record.text("scope") == "fast":
        return False
    code = exit_code_of(record)
    if code is None or no_verdict(code):
        return False
    failed = code != 0
    asleep = record.data.get("slept") is True
    return (failed and not asleep) or (not failed and not tracked and _unclean(record))


def flaky_reason(records: Sequence[Record], ticket_id: str, tree: str, failed: str) -> str:
    """Why the bug of the log `failed` is filed: one of three forms."""
    run = _first_failure(records, tree, failed)
    retried = run.data.get("retried") if run is not None else None
    steps = [str(step) for step in retried] if isinstance(retried, list) else []
    opening = f"Filed by the board when the checks of {ticket_id} passed on tree {tree}"
    if steps:
        return (
            f"{opening} with {', '.join(steps)} failing and then passing when the gate ran it "
            f"again. The run is logged at {failed}."
        )
    if run is not None and run.data.get("log_unread") is True:
        return f"{opening} with a log that could not be read when they were recorded: {failed}."
    return f"{opening} after failing there. The failed run is logged at {failed}."

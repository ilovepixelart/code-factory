"""The merge evidence displayed for a single pull request."""

from code_factory.board.models import ActivityRecord
from code_factory.board.rules.parts import merge_receipt


def test_merge_receipt_keeps_only_the_displayed_pull_and_distinguishes_an_owner_approval() -> None:
    def event(kind: str, url: str, head: str, by: str = "") -> ActivityRecord:
        return ActivityRecord(kind=kind, at=1, data={"url": url, "head": head, "by": by})

    events = [
        event("merge_started", "old-url", "other", "owner"),
        event("merge_started", "pull", "unattended"),
        event("merged_pull_request", "pull", "new"),
    ]
    assert merge_receipt(events, "pull", None, "") == {"merged": "new"}
    events.insert(2, event("merge_started", "pull", "new", "owner"))
    assert merge_receipt(events, "pull", {"commit": "new", "passed": True}, "old") == {
        "checked": "new",
        "reviewed": "old",
        "approved": "new",
        "merged": "new",
    }

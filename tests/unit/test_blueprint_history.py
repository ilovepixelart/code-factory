"""Historical replay counts tickets only once and reports an absent cohort explicitly."""

import runpy

from repo_files import ROOT


def test_historical_rates_use_only_matching_tickets() -> None:
    replay = runpy.run_path(str(ROOT / "scripts/blueprint_history.py"))
    outcome, summarize = replay["Outcome"], replay["summarize"]
    rows = [
        outcome("bug", ["ui"], True, True, False, True),
        outcome("bug", ["ui"], False, False, True, True),
        outcome("feature", ["ui"], True, True, False, False),
        outcome("bug", ["api"], True, False, True, True),
    ]
    assert summarize(rows, "ui") == {
        "tickets_with_runs": 4,
        "matched": 2,
        "with_questions": 1,
        "with_owner_answer": 1,
        "question_rate": 0.5,
        "owner_answer_rate": 0.5,
        "with_passing_check": 2,
        "merged": 1,
    }
    assert summarize(rows, "missing")["question_rate"] is None

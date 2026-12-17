"""Benchmark snapshots keep retries, uncertain evidence and omissions visible."""

from pathlib import Path
from runpy import run_path

import pytest

compare = run_path(str(Path(__file__).resolve().parents[3] / "scripts/build_outcomes.py"))[
    "compare"
]


def test_build_comparison_uses_the_first_decisive_check_on_the_produced_tip() -> None:
    run = {
        "stage": "build",
        "agent": "codex",
        "model": "m",
        "started_at": "2026-12-14T00:10:00+01:00",
        "ended_at": "2026-12-14T00:12:00+01:00",
    }
    check = {
        "scope": "full",
        "attribution": "exact_commit",
        "commit": "b",
        "producer_run_ids": ["one"],
        "verdict": "passed",
    }
    receipt = {
        "kind": "context_formatted",
        "data": {"run_id": "one", "emitted": [{"id": "x", "characters": 32}]},
    }
    report = {
        "ticket": {"number": 1, "repository": "repo"},
        "runs": [
            {**run, "id": "one", "commits": ["a", "b"], "cost": "0.00"},
            {**run, "id": "two", "commits": ["c"], "cost": None},
        ],
        "checks": [
            {**check, "commit": "a"},
            {**check, "scope": "fast"},
            {**check, "verdict": "no_verdict"},
            {**check, "verdict": "failed"},
            check,
            {**check, "commit": "c", "attribution": "multiple_producers"},
        ],
        "context_receipts": [
            receipt,
            receipt,
            {"kind": "context_formatted", "data": {"run_id": "one", "omitted": ["x", "y"]}},
        ],
    }
    result = compare([report], "full")
    first, later = result["agents"]
    assert first["pass_rate"] == 0
    assert first["median_usd"] == 0
    assert first["median_seconds"] == 120
    assert later["unknown"] == 1
    assert later["pass_rate"] is None
    assert later["verified_share"] == 0
    assert later["median_usd"] is None
    assert result["weekly"][0]["week"] == "2026-W50"
    assert [(r["entry"], r["receipt"], r["failed"]) for r in result["memory"]] == [
        ("x", "emitted", 1),
        ("y", "omitted", 1),
    ]
    assert result["memory"][0]["known_characters"] == 64
    assert result["memory"][0]["emissions"] == 2
    assert result["memory"][1]["known_characters"] is None
    assert compare([report], "fast")["agents"][0]["passed"] == 1
    with pytest.raises(ValueError, match="Duplicate snapshot"):
        compare([report, report], "full")


def test_merged_ticket_counts_replacements_once_and_preserves_missing_times() -> None:
    start, end = "2026-12-14T10:00:00Z", "2026-12-14T11:00:00Z"
    report = {
        "ticket": {"number": 1, "repository": "repo"},
        "runs": [
            {"started_at": start, "stage": "spec", "cost": "10"},
            {"started_at": start, "stage": "review", "cost": "20", "cost_estimated": True},
            {"started_at": end, "stage": "review", "cost": None},
        ],
        "checks": [{"scope": "fast", "queued_at": start, "started_at": end}],
        "question_times": [{"created_at": start, "answered_at": None}],
        "context_receipts": [],
        "pull_requests": [
            {"merged_at": start, "active_minutes": 0},
            {"merged_at": end, "active_minutes": 10},
        ],
        "merge_evidence": [{"reverted": True}],
    }
    row = compare([report], "full")["delivery"][0]
    assert row["merged_tickets"] == 1
    assert row["median_run_usd"] == 30
    assert row["estimated"] == 1
    assert row["median_owner_minutes"] == 10
    assert row["question_wait"]["median_seconds"] is None
    assert row["check_queue"]["median_seconds"] == 3600
    assert row["with_observed_revert"] == 1


@pytest.mark.parametrize(
    ("emitted_fails", "expected"),
    [(True, "review for rewrite or retirement"), (False, "review for promotion")],
)
def test_lesson_advice_is_bounded_to_reviewed_first_heads(
    emitted_fails: bool, expected: str
) -> None:
    reports = []
    for i in range(20):
        emitted = i < 10
        at = "2026-12-15T10:00:00Z"
        receipt = {"emitted": [{"id": "lesson"}]} if emitted else {"omitted": ["lesson"]}
        finding = {"kind": "finding", "by": "run:review", "at": at, "data": {"rule": "refund"}}
        reports.append(
            {
                "ticket": {"repository": "r", "type": "bug", "number": i},
                "runs": [
                    {
                        "stage": "build",
                        "id": "b",
                        "agent": "a",
                        "model": "m",
                        "started_at": at,
                        "ended_at": at,
                        "commits": ["c"],
                        "tokens": 70,
                    }
                ],
                "launch_context": [
                    {
                        "data": {
                            "run": "b",
                            "template_version": "v1",
                            "prompt_bytes": 123,
                            "guidance_bytes": 0,
                        }
                    }
                ],
                "context_receipts": [
                    {"kind": "context_formatted", "data": {"run_id": "b", **receipt}}
                ],
                "checks": [],
                "reviews": [{"head": "c", "at": at, "run_id": "review", "outcome": "passed"}],
                "findings": [finding] if emitted == emitted_fails else [],
                "pull_requests": [{"merged_at": at, "interventions": 0, "escaped_defects": 1}],
            }
        )
    result = compare(reports, "full", {"lesson": "refund"})
    assert result["lesson_reviews"][0]["suggestion"] == expected
    assert (
        compare(reports[:-1], "full", {"lesson": "refund"})["lesson_reviews"][0]["suggestion"]
        == "collect more evidence"
    )
    assert result["delivery"][0]["autonomous_rate"] == 1
    assert result["delivery"][0]["escaped_defect_rate"] == 1
    prompt = result["prompts"][0]
    assert prompt["median_guidance_bytes"] == 0
    assert prompt["guidance_measured"] == prompt["runs"]
    assert (
        prompt["template"],
        prompt["category"],
        prompt["median_prompt_bytes"],
        prompt["median_run_tokens"],
    ) == ("v1", "bug", 123, 70)


def test_repeat_and_merge_review_require_specific_heads_and_timely_checks() -> None:
    at = "2026-12-15T10:00:00Z"
    report = {
        "ticket": {"repository": "repo", "number": 9},
        "runs": [
            {"id": head, "stage": "build", "commits": [head], "started_at": at} for head in "abc"
        ],
        "checks": [
            {
                "commit": head,
                "scope": "full",
                "attribution": "exact_commit",
                "producer_run_ids": [head],
                "verdict": "passed" if head == "c" else "failed",
                "failed_tests_digest": None if head == "c" else "same",
                "finished_at": at,
            }
            for head in "abc"
        ],
        "pull_requests": [{"merged_at": at, "merge_head": head} for head in ("b", "c", "d", None)],
        "context_receipts": [],
    }
    result = compare([report], "full")
    assert result["delivery"][0]["merge_checks"] == {
        "passed": 1,
        "not_passed": 1,
        "other_head_only": 1,
        "unknown": 1,
    }
    report["checks"].append({**report["checks"][-1], "verdict": None})
    assert compare([report], "full")["delivery"][0]["merge_checks"]["unknown"] == 2
    assert result["weekly"][1]["repeat_comparable"] == 2
    assert result["weekly"][1]["repeat_rate"] == 0.5
    assert compare([report], "fast")["weekly"][1]["repeat_rate"] is None


def test_prompt_stats_split_by_launch_context_and_memory() -> None:
    reports = []
    for number, (context, memory) in enumerate(
        [("one", "a"), ("two", "a"), ("two", "b"), ("one", "a")], 1
    ):
        reports.append(
            {
                "ticket": {"repository": "example", "number": number, "type": "bug"},
                "runs": [
                    {
                        "id": "r",
                        "stage": "build",
                        "memory_digest": memory,
                        "started_at": "2026-01-01T00:00:00Z",
                    }
                ],
                "launch_context": [
                    {"data": {"run": "r", "context_version": context, "template_version": "v1"}}
                ],
                "checks": [],
                "pull_requests": [],
                "context_receipts": [],
            }
        )
    rows = compare(reports, "full")["prompts"]
    assert all(r["guidance_measured"] == 0 and r["median_guidance_bytes"] is None for r in rows)
    assert [(r["context_version"], r["memory_version"], r["runs"]) for r in rows] == [
        ("one", "a", 2),
        ("two", "a", 1),
        ("two", "b", 1),
    ]

"""Recommendation thresholds, comparison boundaries and memory evidence."""

from pathlib import Path
from runpy import run_path
from typing import Any

import pytest

learning = run_path(str(Path(__file__).resolve().parents[3] / "scripts/learning.py"))
compare = learning["comparisons"]
review = learning["memory_reviews"]


def sample(template: str, wins: int) -> dict[str, Any]:
    return {
        "repository": "demo",
        "category": "bug",
        "agent": "agent",
        "model": "model",
        "runtime": "local",
        "attempt": "first",
        "stage": "build",
        "template": template,
        "runs": 40,
        "passed": wins,
        "failed": 40 - wins,
        "unknown": 0,
        "pass_rate": wins / 40,
        "median_prompt_bytes": 500,
        "inputs_recorded": 40,
        "median_input_tokens": 700,
        "median_run_tokens": 900,
        "median_usd": 1.2,
        "median_seconds": 40,
        "priced": 40,
        "estimated": 0,
        "timed": 40,
    }


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, "review for promotion"),
        ({"inputs_recorded": 39}, "verify input usage"),
        ({"median_input_tokens": 701}, "review increased input context"),
        ({"estimated": 1}, "verify cost and duration"),
        ({"median_usd": 2}, "review quality and cost tradeoff"),
        ({"runs": 60, "unknown": 20}, "collect more verified results"),
        ({"passed": 10, "failed": 6, "runs": 16}, "collect more verified results"),
    ],
)
def test_suggestions_require_comparable_complete_evidence(
    changes: dict[str, Any], expected: str
) -> None:
    before = sample("a", 15)
    after = sample("b", 39) | changes
    result = compare([before, after], ("a", "b"))
    assert result[0]["suggestion"] == expected


def test_regression_and_inconclusive_results_are_distinct_from_unmatched_groups() -> None:
    first, second = sample("a", 39), sample("b", 15)
    assert "regression" in compare([first, second], ("a", "b"))[0]["suggestion"]
    assert compare([first, sample("b", 38)], ("a", "b"))[0]["suggestion"] == "inconclusive"
    for key in ("model", "agent", "category", "repository", "runtime", "attempt", "stage"):
        assert compare([first, second | {key: "other"}], ("a", "b")) == []


def test_memory_reviews_only_surface_matching_lines_in_one_response_and_separate_versions() -> None:
    def receipt(*pairs: tuple[str, str]) -> dict[str, Any]:
        return {
            "kind": "context_formatted",
            "data": {"emitted": [{"id": i, "digest": d} for i, d in pairs]},
        }

    report = {
        "ticket": {"repository": "shop"},
        "context_receipts": [
            receipt(("a", "one"), ("b", "one")),
            receipt(("b", "two")),
            receipt(("c", "two")),
        ],
    }
    duplicate, mixed = review([report])
    assert duplicate["entries"] == ["a", "b"]
    assert duplicate["extra_emissions"] == 1
    assert mixed["entries"] == ["b"]
    assert mixed["versions"] == 2


def test_current_template_compares_only_matching_first_builds() -> None:
    rows = [sample(v, 15) for v in ("old", "custom", "unknown")]
    rows.extend([sample("other", 10) | {"model": "different"}, sample("new", 39)])
    results = learning["recommendations"](rows, "new")
    assert [r["baseline_version"] for r in results] == ["old"]
    assert results[0]["suggestion"] == "review for promotion"

"""Diagnostic exposure and the outcomes of restarts on the same commit."""

from pathlib import Path
from runpy import run_path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/build_recovery.py"


def snapshot(number: int) -> dict[str, Any]:
    runs = [
        {
            "id": str(i),
            "stage": "build",
            "started_at": f"2026-01-01T00:0{i}:00Z",
            "ended_at": f"2026-01-01T00:0{i}:30Z",
            "settled_at": f"2026-01-01T00:0{i}:31Z",
            "exit_code": -257,
            "head": "base",
            "commits": [],
            "tokens": 72,
        }
        for i in range(3)
    ]
    return {
        "ticket": {"number": number, "repository": "demo", "type": "bug"},
        "runs": runs,
        "checks": [],
        "launch_context": [],
    }


def test_recovery_evidence_separates_unmarked_history_from_observed_handoffs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    recoveries = run_path(str(SCRIPT))["recoveries"]
    win, pending, missing = snapshot(1), snapshot(2), snapshot(3)
    win["runs"][-1].update(exit_code=0, commits=["new"])
    win["launch_context"] = [{"data": {"run": "2", "recovery_strategy": "diagnose"}}]
    win["checks"] = [
        {
            "scope": "full",
            "attribution": "exact_commit",
            "commit": "new",
            "producer_run_ids": ["2"],
            "verdict": "passed",
        }
    ]
    pending["runs"][-1].update(settled_at=None)
    missing["runs"][-1].update(tokens=None)
    results = recoveries([win, pending, missing, snapshot(4)], "full")
    marked, older = results
    assert (marked["strategy"], marked["linked"], marked["passed"]) == ("diagnose", False, 1)
    assert recoveries([win], "fast")[0]["unknown"] == 1
    assert marked["next_step"] == "monitor subsequent recoveries"
    assert older["strategy"] == "unmarked"
    assert older["linked"] is None
    assert "confirm diagnostic guidance" in older["next_step"]
    assert (older["attempts"], older["pending"], older["unknown"]) == (3, 1, 2)
    assert (older["unverified_again"], older["unverified_tokens_recorded"]) == (2, 1)
    assert older["unverified_tokens"] == 72
    assert recoveries([missing], "full")[0]["unverified_tokens"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"head": "other"},
        {"attempt": 1},
        {"stage": "review"},
        {"started_at": "2026-01-01T00:01:15Z"},
    ],
)
def test_replay_excludes_changed_or_concurrent_work(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    row = snapshot(1)
    row["runs"][-1].update(change)
    assert not run_path(str(SCRIPT))["recoveries"]([row], "full")


def test_recheck_diagnostic_outcomes_by_template(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    recoveries = run_path(str(SCRIPT))["recoveries"]
    cases = [snapshot(i) for i in range(3)]
    for index, row in enumerate(cases):
        row["launch_context"] = [
            {
                "data": {
                    "run": "2",
                    "recovery_strategy": "diagnose",
                    "harness": "local",
                    "template_version": str(index),
                }
            }
        ]
    for row in cases[1:]:
        row["runs"][-1].update(exit_code=0, commits=["new"])
    cases[1]["checks"] = [
        {
            "scope": "full",
            "attribution": "exact_commit",
            "commit": "new",
            "producer_run_ids": ["2"],
            "verdict": "failed",
        }
    ]
    repeated, failed, unchecked = recoveries(cases, "full")
    assert "blockers" in repeated["next_step"]
    assert "failed check" in failed["next_step"]
    assert "selected scope" in unchecked["next_step"]
    cases[0]["runs"][0]["settled_at"] = "2026-01-02T00:00:00Z"
    assert not recoveries(cases[:1], "full")


def test_first_inspection_and_repeated_empty_diagnostic_are_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    report = run_path(str(SCRIPT))["recoveries"]
    case = snapshot(1)
    case["launch_context"] = [
        {"data": {"run": "1", "retry_of": "0", "recovery_strategy": "inspect"}},
        {"data": {"run": "2", "retry_of": "1", "recovery_strategy": "diagnose"}},
    ]
    case["runs"][1].update(cost=0, tokens=0)
    diagnostic, inspect = report([case], "full")
    assert inspect["strategy"] == "inspect"
    assert inspect["three_empty"] == 0
    assert inspect["usd"] == inspect["tokens"] == 0
    assert diagnostic["three_empty"] == 1
    assert diagnostic["verified_rate"] is None
    assert diagnostic["usd"] is None
    case["launch_context"][0]["data"]["retry_of"] = "other"
    assert report([case], "full") == [diagnostic]


def test_recovery_rates_use_only_decisive_checks_and_settled_spend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    report = run_path(str(SCRIPT))["recoveries"]
    cases = [snapshot(i) for i in range(4)]
    for case, verdict in zip(cases, ("passed", "failed", None, "passed"), strict=True):
        case["runs"][2].update(exit_code=0, commits=["new"], cost=1.5, cost_estimated=True)
        case["launch_context"] = [{"data": {"run": "2", "recovery_strategy": "diagnose"}}]
        case["checks"] = [
            {
                "scope": "full",
                "attribution": "exact_commit",
                "commit": "new",
                "producer_run_ids": ["2"],
                "verdict": verdict,
            }
        ]
    cases[2]["runs"][2].update(cost=None, tokens=None)
    cases[3]["runs"][2].update(settled_at=None)
    [result] = report(cases, "full")
    assert (result["passed"], result["failed"], result["unknown"], result["pending"]) == (
        1,
        1,
        1,
        1,
    )
    assert result["verified_rate"] == 0.5
    assert (result["priced"], result["estimated"], result["usd"]) == (2, 2, 3)
    assert (result["measured"], result["tokens"]) == (2, 144)

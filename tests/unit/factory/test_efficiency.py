"""Read-only first-build measurements with explicit denominators."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from runpy import run_path

import pytest


def test_efficiency_uses_first_check_and_complete_prices_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scripts = Path(__file__).resolve().parents[3] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    measure = run_path(str(scripts / "efficiency.py"))["efficiency"]
    now = datetime(2026, 1, 1, tzinfo=UTC)
    row = {
        "stage": "build",
        "started_at": now,
        "tokens": 5,
        "cost": 0,
        "id": "b",
        "commits": ["tip"],
    }
    check = {
        "scope": "full",
        "attribution": "exact_commit",
        "producer_run_ids": ["b"],
        "commit": "tip",
        "verdict": "failed",
    }
    pull = {"merged_at": now + timedelta(seconds=60), "interventions": 1}
    report = {
        "runs": [{**row, "stage": "spec", "id": "s"}, row, {**row, "id": "retry", "cost": None}],
        "checks": [check, {**check, "verdict": "passed"}],
        "pull_requests": [pull, pull],
    }
    (tmp_path / "b.log").write_text(
        '{"type":"result","usage":{"input_tokens":3,"output_tokens":2}}'
    )
    result = measure([report], "full", tmp_path)
    assert result["first_build_pass_rate"] == 0
    assert result["additional_builds_per_ticket"] == 1
    assert result["median_ticket_usd"] is None
    assert result["median_spec_to_merge_s"] == 60
    assert result["intervention_rate"] == 1
    assert result["merged"] == 1
    assert result["stages"]["build"]["input"] == 3
    assert result["stages"]["build"]["output"] == 2
    assert result["stages"]["build"]["split_runs"] == 1
    assert result["stages"]["spec"]["input"] is None
    assert measure([], "full")["first_build_pass_rate"] is None
    report["pull_requests"] = []
    row["tokens"] = 7
    assert measure([report], "full", tmp_path)["stages"]["build"]["split_runs"] == 0


def test_scenario_requires_matching_usage_and_preserves_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    scripts = Path(__file__).resolve().parents[3] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    api = run_path(str(scripts / "efficiency.py"))
    rates = api["RATES"].validate_json('{"m":{"input":2,"output":5}}')
    for raw in (
        '{"input":-1,"output":0}',
        '{"input":true,"output":1}',
        '{"input":1}',
        '{"input":NaN,"output":0}',
    ):
        with pytest.raises(ValueError, match="validation error"):
            api["RATES"].validate_json('{"m":' + raw + "}")
    (tmp_path / "x.log").write_text(
        '{"type":"result","usage":{"input_tokens":3,"output_tokens":2}}'
    )
    row = {"model": "m", "tokens": 5, "id": "x", "cost": None}
    runs = [row, row | {"cost": 0}, row | {"model": "m-v2"}, row | {"tokens": 4}]
    api["enrich"]([{"runs": runs}], tmp_path, rates)
    assert [r["cost"] for r in runs] == [pytest.approx(0.000016), 0, None, None]
    assert runs[0]["cost_estimated"] is True
    assert "input_tokens" not in runs[-1]

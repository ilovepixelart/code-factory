"""Delivery and stage measurements for the first-build cohort in factory_baseline."""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

from build_outcomes import first_verdicts
from pydantic import ConfigDict, Field, TypeAdapter

from code_factory.agents.models.usage import Price
from code_factory.agents.rules.logs import log_usage
from code_factory.agents.rules.spending import estimate

type Row = dict[str, Any]
MAX_BYTES = 8 * 1024 * 1024


class Rate(Price):
    """Explicit scenario prices in USD per million tokens."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    input: float = Field(ge=0)
    output: float = Field(ge=0)


RATES = TypeAdapter(dict[str, Rate])


def enrich(reports: list[Row], directory: Path | None, rates: dict[str, Rate]) -> None:
    """Annotate in-memory snapshots only. Preserve every recorded cost, including zero."""
    for report in reports:
        for run in report["runs"]:
            pair = _split(run, directory)
            if pair is None:
                continue
            run["input_tokens"], run["output_tokens"] = pair
            model = run.get("model")
            if model and model != "unknown" and model in rates and run.get("cost") is None:
                run["cost"] = estimate(rates[model], pair)
                run["cost_estimated"] = True
                run["scenario"] = True


def _split(run: Row, directory: Path | None) -> tuple[int, int] | None:
    """Use only matching local run logs under a directory the operator selected."""
    if directory is None or run.get("tokens") is None:
        return None
    name = str(run["id"]) + ".log"
    path = directory / name
    if Path(name).name != name or path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        usage = log_usage(raw.decode().splitlines())
    except OSError, ValueError, RecursionError:
        return None
    if usage.tokens != run["tokens"] or usage.input_tokens is None or usage.output_tokens is None:
        return None
    return usage.input_tokens, usage.output_tokens


def _usage(rows: list[Row]) -> Row:
    tokens = [r["tokens"] for r in rows if r.get("tokens") is not None]
    pairs = [(r["input_tokens"], r["output_tokens"]) for r in rows if "input_tokens" in r]
    priced = [float(r["cost"]) for r in rows if r.get("cost") is not None]
    return {
        "runs": len(rows),
        "tokens": sum(tokens) if tokens else None,
        "measured": len(tokens),
        "split_runs": len(pairs),
        "input": sum(i for i, _ in pairs) if pairs else None,
        "output": sum(o for _, o in pairs) if pairs else None,
        "priced": len(priced),
        "scenario_estimates": sum(bool(r.get("scenario")) for r in rows),
        "unpriced_by_model": dict(
            Counter(r.get("model") or "unknown" for r in rows if r.get("cost") is None)
        ),
        "usd": sum(priced) if priced else None,
    }


def _merged(report: Row) -> Row | None:
    pulls = [p for p in report["pull_requests"] if p.get("merged_at")]
    if not pulls:
        return None
    end: datetime = max(p["merged_at"] for p in pulls)
    rows = [r for r in report["runs"] if r["started_at"] < end]
    start = min((r["started_at"] for r in rows if r["stage"] == "spec"), default=None)
    complete = bool(rows) and all(r.get("cost") is not None for r in rows)
    observed = all(p.get("interventions") is not None for p in pulls)
    return {
        "usd": sum(float(r["cost"]) for r in rows) if complete else None,
        "estimated": complete and any(r.get("cost_estimated") for r in rows),
        "seconds": (end - start).total_seconds() if start else None,
        "assisted": any(p["interventions"] > 0 for p in pulls) if observed else None,
    }


def _local_reviews(reports: list[Row], scope: str) -> Row:
    """Last observed local Review, with a separate exact-head gate and review verdict."""
    ready = checked = passed = 0
    costs: list[float] = []
    estimated = 0
    for report in reports:
        local = report.get("local_review")
        if not local or report["pull_requests"]:
            continue
        ready += 1
        checks = [
            c for c in report["checks"] if c["scope"] == scope and c["commit"] == local["head"]
        ]
        if not checks or checks[-1]["state"] != "finished" or checks[-1]["verdict"] != "passed":
            continue
        checked += 1
        if local["outcome"] != "passed":
            continue
        passed += 1
        runs = report["runs"]
        if runs and all(r.get("cost") is not None and r.get("ended_at") for r in runs):
            costs.append(sum(float(r["cost"]) for r in runs))
            estimated += any(r.get("cost_estimated") for r in runs)
    return {
        "ready": ready,
        "checked": checked,
        "passed": passed,
        "priced": len(costs),
        "estimated": estimated,
        "median_spend_to_date_usd": median(costs) if costs else None,
    }


def efficiency(reports: list[Row], scope: str, directory: Path | None = None) -> Row:
    """Count repeats separately from check failures and unknown verdicts."""
    if directory is not None:
        reports = [dict(r, runs=[dict(run) for run in r["runs"]]) for r in reports]
        enrich(reports, directory, {})
    stages: dict[str, list[Row]] = defaultdict(list)
    verdicts = []
    repeats = 0
    for report in reports:
        for row in report["runs"]:
            stages[row["stage"]].append(row)
        builds = [r for r in report["runs"] if r["stage"] == "build"]
        repeats += len(builds) - 1
        first = builds[0]
        if first.get("commits"):
            key = (first["id"], first["commits"][-1])
            check = first_verdicts(report, scope).get(key)
            if check is not None:
                verdicts.append(check["verdict"] == "passed")
    merged = [m for report in reports if (m := _merged(report)) is not None]
    costs = [m["usd"] for m in merged if m["usd"] is not None]
    durations = [m["seconds"] for m in merged if m["seconds"] is not None]
    observed = [m["assisted"] for m in merged if m["assisted"] is not None]
    return {
        "tickets": len(reports),
        "local_review": _local_reviews(reports, scope),
        "merged": len(merged),
        "priced": len(costs),
        "estimated": sum(m["estimated"] for m in merged),
        "median_ticket_usd": median(costs) if costs else None,
        "timed": len(durations),
        "median_spec_to_merge_s": median(durations) if durations else None,
        "observed": len(observed),
        "intervention_rate": sum(observed) / len(observed) if observed else None,
        "first_build_checked": len(verdicts),
        "first_build_passed": sum(verdicts),
        "first_build_pass_rate": sum(verdicts) / len(verdicts) if verdicts else None,
        "additional_builds": repeats,
        "additional_builds_per_ticket": repeats / len(reports) if reports else None,
        "stages": {stage: _usage(rows) for stage, rows in sorted(stages.items())},
    }

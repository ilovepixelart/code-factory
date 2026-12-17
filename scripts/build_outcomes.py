"""Compare Build runs and formatted memory receipts across saved ticket_evidence JSON files."""

import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MIN_REVIEWED = 10
REVIEW_GAP = 0.2

type Row = dict[str, Any]


def _time(value: str | datetime) -> datetime:
    return (value if isinstance(value, datetime) else datetime.fromisoformat(value)).astimezone(UTC)


def _summary(rows: list[Row]) -> Row:
    inputs = [r["input_tokens"] for r in rows if r.get("input_tokens") is not None]
    guidance = [r["guidance_bytes"] for r in rows if r.get("guidance_bytes") is not None]
    sizes = [r["prompt_bytes"] for r in rows if r.get("prompt_bytes") is not None]
    tokens = [r["tokens"] for r in rows if r.get("tokens") is not None]
    costs = [float(r["cost"]) for r in rows if r.get("cost") is not None]
    durations = [
        (_time(r["ended_at"]) - _time(r["started_at"])).total_seconds()
        for r in rows
        if r.get("ended_at")
    ]
    valid = [d for d in durations if d >= 0]
    comparisons = [r["repeated"] for r in rows if r.get("repeated") is not None]
    passed = sum(r["verdict"] == "passed" for r in rows)
    failed = sum(r["verdict"] == "failed" for r in rows)
    return {
        "runs": len(rows),
        "repeat_comparable": len(comparisons),
        "repeat_rate": sum(comparisons) / len(comparisons) if comparisons else None,
        "prompts_measured": len(sizes),
        "guidance_measured": len(guidance),
        "median_guidance_bytes": statistics.median(guidance) if guidance else None,
        "median_prompt_bytes": statistics.median(sizes) if sizes else None,
        "inputs_recorded": len(inputs),
        "median_input_tokens": statistics.median(inputs) if inputs else None,
        "tokens_recorded": len(tokens),
        "median_run_tokens": statistics.median(tokens) if tokens else None,
        "passed": passed,
        "failed": failed,
        "unknown": len(rows) - passed - failed,
        "verified_share": (passed + failed) / len(rows),
        "pass_rate": passed / (passed + failed) if passed + failed else None,
        "priced": len(costs),
        "unpriced_rate": 1 - len(costs) / len(rows),
        "estimated": sum(bool(r.get("cost_estimated")) for r in rows if r.get("cost") is not None),
        "median_usd": statistics.median(costs) if costs else None,
        "timed": len(valid),
        "median_seconds": statistics.median(valid) if valid else None,
    }


def _receipts(report: Row) -> dict[str, dict[str, list[int | None]]]:
    """Collapse repeated hooks. Keep each emission length but count the run once."""
    by_run: dict[str, dict[str, list[int | None]]] = defaultdict(dict)
    for receipt in report["context_receipts"]:
        data = receipt["data"]
        if receipt["kind"] != "context_formatted" or not data.get("run_id"):
            continue
        entries = by_run[data["run_id"]]
        for key in data.get("omitted", []):
            entries.setdefault(key, [])
        for item in data.get("emitted", []):
            entries.setdefault(item["id"], []).append(item.get("characters"))
    return by_run


def _exposure(rows: list[Row]) -> Row:
    lengths = [length for row in rows for length in row["lengths"]]
    known = [length for length in lengths if length is not None]
    return {
        "emissions": len(lengths),
        "measured_emissions": len(known),
        "known_characters": sum(known) if known else None,
    }


def first_verdicts(report: Row, scope: str) -> dict[tuple[str, str], Row]:
    """Reports order checks by queue time and ID. A rerun cannot erase the first verdict."""
    outcomes: dict[tuple[str, str], Row] = {}
    for check in report["checks"]:
        if (
            check["scope"] == scope
            and check["attribution"] == "exact_commit"
            and check["verdict"] in {"passed", "failed"}
        ):
            key = (check["producer_run_ids"][0], check["commit"])
            outcomes.setdefault(key, check)
    return outcomes


def _wait(rows: list[Row], start: str, end: str) -> Row:
    durations = [
        (_time(r[end]) - _time(r[start])).total_seconds()
        for r in rows
        if r.get(start) and r.get(end)
    ]
    valid = [d for d in durations if d >= 0]
    return {
        "observations": len(rows),
        "timed": len(valid),
        "median_seconds": statistics.median(valid) if valid else None,
    }


def _verification(report: Row, scope: str) -> list[str]:
    """Which merge heads had a passing local check in this scope before merge?"""
    result = []
    for pull in report["pull_requests"]:
        if not pull.get("merged_at"):
            continue
        checks = [
            c
            for c in report["checks"]
            if c["scope"] == scope
            and c.get("finished_at")
            and _time(c["finished_at"]) <= _time(pull["merged_at"])
        ]
        head = pull.get("merge_head")
        exact = [c for c in checks if c["commit"] == head]
        if not head:
            result.append("unknown")
        elif exact:
            result.append(
                {"passed": "passed", "failed": "not_passed"}.get(exact[-1]["verdict"], "unknown")
            )
        elif any(c["verdict"] == "passed" for c in checks):
            result.append("other_head_only")
        else:
            result.append("unknown")
    return result


def _delivery(reports: list[Row], scope: str) -> Row:
    """Each merged ticket contributes once, up to its last recorded PR merge."""
    verification = [status for report in reports for status in _verification(report, scope)]
    costs: list[float] = []
    minutes: list[int] = []
    estimated = 0
    classified = reverted = 0
    interventions: list[int] = []
    defects: list[int] = []
    for report in reports:
        merges = [p for p in report["pull_requests"] if p.get("merged_at")]
        end = max(_time(p["merged_at"]) for p in merges)
        runs = [r for r in report["runs"] if _time(r["started_at"]) < end]
        if runs and all(r.get("cost") is not None for r in runs):
            costs.append(sum(float(r["cost"]) for r in runs))
            estimated += any(r.get("cost_estimated") for r in runs)
        if all(p.get("active_minutes") is not None for p in merges):
            minutes.append(sum(p["active_minutes"] for p in merges))
        if all(p.get("interventions") is not None for p in merges):
            interventions.append(sum(p["interventions"] for p in merges))
        if all(p.get("escaped_defects") is not None for p in merges):
            defects.append(sum(p["escaped_defects"] for p in merges))
        evidence = report.get("merge_evidence", [])
        if evidence:
            classified += 1
            reverted += any(m["reverted"] for m in evidence)
    return {
        "merged_tickets": len(reports),
        "merge_checks": {
            key: verification.count(key)
            for key in ("passed", "not_passed", "other_head_only", "unknown")
        },
        "priced": len(costs),
        "estimated": estimated,
        "median_run_usd": statistics.median(costs) if costs else None,
        "owner_recorded": len(minutes),
        "median_owner_minutes": statistics.median(minutes) if minutes else None,
        "interventions_assessed": len(interventions),
        "autonomous_rate": interventions.count(0) / len(interventions) if interventions else None,
        "defects_assessed": len(defects),
        "escaped_defect_rate": sum(d > 0 for d in defects) / len(defects) if defects else None,
        "with_merge_evidence": classified,
        "with_observed_revert": reverted,
        "question_wait": _wait(
            [q for r in reports for q in r.get("question_times", [])], "created_at", "answered_at"
        ),
        "check_queue": _wait([c for r in reports for c in r["checks"]], "queued_at", "started_at"),
    }


def _lesson_reviews(memory: dict[tuple[str, ...], list[Row]]) -> list[Row]:
    """Only compare reviewed first builds with an explicit lesson to rule mapping."""
    reviews = []
    for repo, key, status, kind in sorted(memory):
        if kind != "first" or status != "emitted":
            continue

        def counts(rows: list[Row]) -> tuple[int, int]:
            known = [row["recurrence"] for row in rows if row["recurrence"] is not None]
            return len(known), sum(known)

        exposed, seen = counts(memory[repo, key, status, kind])
        omitted, baseline = counts(memory.get((repo, key, "omitted", kind), []))
        if not exposed and not omitted:
            continue
        action = "collect more evidence"
        if min(exposed, omitted) >= MIN_REVIEWED:
            gap = baseline / omitted - seen / exposed
            if gap >= REVIEW_GAP:
                action = "review for promotion"
            elif gap <= -REVIEW_GAP:
                action = "review for rewrite or retirement"
            else:
                action = "monitor"
        reviews.append(
            {
                "repository": repo,
                "entry": key,
                "reviewed_emitted": exposed,
                "recurrences_emitted": seen,
                "reviewed_omitted": omitted,
                "recurrences_omitted": baseline,
                "suggestion": action,
            }
        )
    return reviews


def _review_rules(report: Row, run: Row, attempts: list[Row]) -> set[str] | None:
    """Require an unambiguous first tip and a review before the next Build."""
    if not run["commits"] or not run.get("ended_at"):
        return None
    head = run["commits"][-1]
    if sum(head in (r.get("commits") or []) for r in report["runs"]) != 1:
        return None
    start = _time(run["ended_at"])
    end = _time(attempts[1]["started_at"]) if len(attempts) > 1 else None
    for review in report.get("reviews", []):
        at = _time(review["at"])
        if (
            review.get("outcome") in {"passed", "returned"}
            and review.get("run_id")
            and review["head"] == head
            and start <= at
            and (end is None or at < end)
        ):
            return {
                f["data"]["rule"]
                for f in report.get("findings", [])
                if f["kind"] == "finding"
                and f.get("by") in {review["run_id"], "run:" + review["run_id"]}
                and f["data"].get("rule")
                and start <= _time(f["at"]) <= at
            }
    return None


def compare(reports: list[Row], scope: str, lessons: dict[str, str] | None = None) -> Row:
    """Keep repositories, first builds, subsequent attempts and check scopes distinct."""
    prompts: dict[tuple[str, ...], list[Row]] = defaultdict(list)
    agents: dict[tuple[str, ...], list[Row]] = defaultdict(list)
    memory: dict[tuple[str, ...], list[Row]] = defaultdict(list)
    weeks: dict[tuple[str, ...], list[Row]] = defaultdict(list)
    deliveries: dict[tuple[str, str], list[Row]] = defaultdict(list)
    seen = set()
    for report in reports:
        repo = report["ticket"]["repository"]
        ticket = (repo, report["ticket"]["number"])
        if ticket in seen:
            raise ValueError(f"Duplicate snapshot for {repo} CF-{ticket[1]}")
        seen.add(ticket)
        landed = [
            _time(p["merged_at"]) for p in report.get("pull_requests", []) if p.get("merged_at")
        ]
        if landed:
            deliveries[repo, max(landed).strftime("%G-W%V")].append(report)
        outcomes = first_verdicts(report, scope)
        receipts = _receipts(report)
        launches = {
            e["data"]["run"]: e["data"]
            for e in report.get("launch_context", [])
            if e["data"].get("run")
        }
        attempts = [run for run in report["runs"] if run["stage"] == "build"]
        previous: Row = {}
        visited: set[str] = set()
        for run in report["runs"]:
            stage = run["stage"]
            head = run["commits"][-1] if stage == "build" and run.get("commits") else None
            launch = launches.get(run.get("id"), {})
            check = outcomes.get((run.get("id"), head), {}) if head else {}
            row = {
                **run,
                "verdict": check.get("verdict"),
                "prompt_bytes": launch.get("prompt_bytes"),
                "guidance_bytes": launch.get("guidance_bytes"),
            }
            kind = "subsequent" if stage in visited else "first"
            visited.add(stage)
            cohort = (
                repo,
                report["ticket"].get("type", "unknown"),
                run.get("agent") or "unknown",
                run.get("model") or "unknown",
                kind,
            )
            prompts[
                *cohort,
                stage,
                launch.get("harness") or "unknown",
                launch.get("template_version") or "unknown",
                launch.get("context_version") or "unknown",
                run.get("memory_digest") or "unknown",
            ].append(row)
            if stage != "build":
                continue
            if previous.get("verdict") == "failed" and previous.get("failed_tests_digest"):
                if check.get("verdict") == "passed":
                    row["repeated"] = False
                elif check.get("failed_tests_digest") and previous.get("commit") != head:
                    row["repeated"] = (
                        check["failed_tests_digest"] == previous["failed_tests_digest"]
                    )
            previous = check
            week = _time(run["started_at"]).strftime("%G-W%V")
            weeks[repo, week, kind].append(row)
            agents[cohort].append(row)
            rules = (
                _review_rules(report, run, attempts) if bool(lessons) and kind == "first" else None
            )
            for key, lengths in receipts.get(run["id"], {}).items():
                status = "emitted" if lengths else "omitted"
                rule = (lessons or {}).get(key)
                recurrence = rule in rules if rules is not None and rule is not None else None
                memory[repo, key, status, kind].append(
                    {**row, "lengths": lengths, "recurrence": recurrence}
                )
    return {
        "scope": scope,
        "tickets": len(seen),
        "delivery": [
            {"repository": repo, "week": week, **_delivery(group, scope)}
            for (repo, week), group in sorted(deliveries.items())
        ],
        "weekly": [
            {"repository": repo, "week": week, "attempt": kind, **_summary(rows)}
            for (repo, week, kind), rows in sorted(weeks.items())
        ],
        "prompts": [
            {
                "repository": repo,
                "category": category,
                "agent": agent,
                "model": model,
                "attempt": kind,
                "template": version,
                "context_version": context,
                "memory_version": memory_version,
                "runtime": runtime,
                "stage": stage,
                **_summary(rows),
            }
            for (
                repo,
                category,
                agent,
                model,
                kind,
                stage,
                runtime,
                version,
                context,
                memory_version,
            ), rows in sorted(prompts.items())
        ],
        "agents": [
            {
                "repository": repo,
                "category": category,
                "agent": agent,
                "model": model,
                "attempt": kind,
                **_summary(rows),
            }
            for (repo, category, agent, model, kind), rows in sorted(agents.items())
        ],
        "lesson_reviews": _lesson_reviews(memory),
        "memory": [
            {
                "repository": repo,
                "entry": key,
                "receipt": status,
                "attempt": kind,
                **_summary(rows),
                **_exposure(rows),
            }
            for (repo, key, status, kind), rows in sorted(memory.items())
        ],
    }


def main() -> int:
    """Print aggregates only, without ticket text, check logs or memory content."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", nargs="+", type=Path)
    parser.add_argument("--scope", choices=("full", "fast", "reached"), default="full")
    parser.add_argument(
        "--lesson-rules", type=Path, help="JSON object mapping memory IDs to review rule names"
    )
    args = parser.parse_args()
    try:
        reports = [json.loads(path.read_text(encoding="utf-8")) for path in args.snapshots]
        lessons = (
            json.loads(args.lesson_rules.read_text(encoding="utf-8")) if args.lesson_rules else {}
        )
        if not isinstance(lessons, dict) or not all(
            isinstance(v, str) and v for v in lessons.values()
        ):
            parser.error("Expected a JSON object of lesson IDs to rule names")
        result = compare(reports, args.scope, lessons)
    except (KeyError, OSError, ValueError) as error:
        parser.error(str(error))
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Replay the empty Build rule and track actual diagnostic handoffs separately."""

from collections import defaultdict
from typing import Any

from build_outcomes import first_verdicts

from code_factory.runs.models import BUILD_UNVERIFIED_CODE, Run
from code_factory.runs.rules.recovery import EMPTY_BUILD_LIMIT, empty_build_head

type Row = dict[str, Any]


def _eligible(history: list[Run], run: Run) -> bool:
    if not run.head or run.stage != "build" or run.attempt or not history:
        return False
    if empty_build_head(history, history[0].id) != run.head:
        return False
    return all(
        prior.settled_at is not None
        and prior.settled_at <= run.started_at
        and prior.ended_at is not None
        and prior.ended_at <= run.started_at
        for prior in history
    )


def _attempts(snapshot: Row, scope: str) -> list[Row]:
    ticket = snapshot["ticket"]
    events = {event["data"].get("run"): event["data"] for event in snapshot["launch_context"]}
    verdicts = first_verdicts(snapshot, scope)
    history: list[Run] = []
    attempts = []
    for raw in snapshot["runs"]:
        run = Run.model_validate(
            {**raw, "repository": ticket["repository"], "ticket_key": f"CF-{ticket['number']}"}
        )
        if _eligible(history, run):
            event = events.get(run.id, {})
            head = (run.commits or [""])[-1]
            attempts.append(
                {
                    "ticket": ticket["number"],
                    "strategy": event.get("recovery_strategy") or "unmarked",
                    "runtime": event.get("harness") or "unknown",
                    "template": event.get("template_version") or "unknown",
                    "agent": run.agent,
                    "model": run.model,
                    "category": ticket["type"],
                    "linked": bool(event.get("retry_of")) if event else None,
                    "verdict": verdicts.get((run.id, head), {}).get("verdict") if head else None,
                    "unverified": run.exit_code == BUILD_UNVERIFIED_CODE,
                    "tokens": run.tokens,
                    "settled": run.settled_at is not None,
                }
            )
        history = [run, *history[: EMPTY_BUILD_LIMIT - 1]]
    return attempts


def _summary(rows: list[Row]) -> Row:
    settled = [r for r in rows if r["settled"]]
    repeated = [r for r in settled if r["unverified"]]
    recorded = [r["tokens"] for r in repeated if r["tokens"] is not None]
    passed = sum(r["verdict"] == "passed" for r in settled)
    failed = sum(r["verdict"] == "failed" for r in settled)
    return {
        "next_step": _next_step(
            rows[0]["strategy"], len(repeated), failed, len(settled) - passed - failed
        ),
        "tickets": len({r["ticket"] for r in rows}),
        "attempts": len(rows),
        "pending": len(rows) - len(settled),
        "unverified_again": len(repeated),
        "unverified_tokens": sum(recorded) if recorded else None,
        "unverified_tokens_recorded": len(recorded),
        "passed": passed,
        "failed": failed,
        "unknown": len(settled) - passed - failed,
    }


def _next_step(strategy: str, repeated: int, failed: int, unknown: int) -> str:
    """Suggest a follow-up on measured evidence without triggering a paid rerun."""
    if repeated:
        if strategy == "diagnose":
            return "review unmet criteria and blockers before repeating the diagnostic"
        return "review empty restarts and confirm diagnostic guidance on the next eligible Build"
    if failed:
        return "inspect the first failed check on the recovery commit"
    if unknown:
        return "verify the recovery commit in the selected scope"
    return "monitor subsequent recoveries"


def recoveries(snapshots: list[Row], scope: str) -> list[Row]:
    """One repository per snapshot cohort. Absence of a marker is not a control."""
    dimensions = ("strategy", "linked", "category", "agent", "model", "runtime", "template")
    groups: dict[tuple[Any, ...], list[Row]] = defaultdict(list)
    for snapshot in snapshots:
        for row in _attempts(snapshot, scope):
            groups[tuple(row[key] for key in dimensions)].append(row)
    return [
        {**dict(zip(dimensions, key, strict=True)), **_summary(rows)}
        for key, rows in sorted(groups.items(), key=lambda item: tuple(map(str, item[0])))
    ]

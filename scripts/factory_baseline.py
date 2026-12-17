"""Read-only aggregates for tickets whose first Build started within the selected period."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from build_outcomes import compare
from build_recovery import recoveries
from efficiency import RATES, Rate, efficiency, enrich
from learning import comparisons, memory_reviews, prompt_coverage, recommendations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from ticket_evidence import report

from code_factory.agents.rules.prompt import template_version
from code_factory.agents.rules.tasks import built_in_task
from code_factory.platform.config import load_settings
from code_factory.platform.db import create_engine

MAX_DAYS = 366


async def baseline(  # noqa: PLR0913  # paired log and pricing inputs
    repository: str,
    days: int,
    scope: str,
    lessons: dict[str, str] | None = None,
    run_logs: Path | None = None,
    *,
    rates: dict[str, Rate] | None = None,
) -> dict[str, Any]:
    """Keep the cohort, attempts and latest observations in one read-only snapshot."""
    engine = create_engine(load_settings())
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            return await cohort(
                conn, repository, days, scope, lessons, run_logs=run_logs, rates=rates
            )
    finally:
        await engine.dispose()


async def cohort(  # noqa: PLR0913  # one read-only connection plus the report options
    conn: AsyncConnection,
    repository: str,
    days: int,
    scope: str,
    lessons: dict[str, str] | None = None,
    *,
    run_logs: Path | None = None,
    rates: dict[str, Rate] | None = None,
) -> dict[str, Any]:
    """Follow all attempts of each eligible ticket so retries never become first attempts."""
    tickets = await conn.scalars(
        text("""
        select r.ticket_key from runs r
        join tickets t on t.repository=r.repository and r.ticket_key='CF-'||t.number
        where r.repository=:repo and r.stage='build' and not t.trashed and not t.scratch
        group by r.ticket_key
        having min(r.started_at)>=now()-make_interval(days=>:days)
           and min(r.started_at)<now()
        order by min(r.started_at),r.ticket_key
    """),
        {"repo": repository, "days": days},
    )
    snapshots = []
    for ticket in tickets:
        item = await report(conn, repository, ticket)
        # Drop private text before retaining any cohort data in memory.
        snapshots.append(
            {
                "ticket": {k: item["ticket"][k] for k in ("repository", "number", "type")},
                **{
                    key: item[key]
                    for key in (
                        "runs",
                        "local_review",
                        "checks",
                        "pull_requests",
                        "context_receipts",
                        "launch_context",
                        "question_times",
                        "merge_evidence",
                    )
                },
            }
        )
        if bool(lessons):
            snapshots[-1]["reviews"] = item["reviews"]
            snapshots[-1]["findings"] = [
                {
                    "kind": f["kind"],
                    "at": f["at"],
                    "by": f["by"],
                    "data": {"rule": f["data"].get("rule")},
                }
                for f in item["findings"]
            ]
    enrich(snapshots, run_logs, rates or {})
    result = compare(snapshots, scope, lessons)
    candidate = template_version("build", built_in_task("build"))
    result["current_build_template"] = candidate
    result["prompt_coverage"] = prompt_coverage(result["prompts"], candidate)
    result["recommendations"] = recommendations(result["prompts"], candidate)
    result["efficiency"] = efficiency(snapshots, scope)
    result["build_recovery"] = recoveries(snapshots, scope)
    reviews = memory_reviews(snapshots)
    mixed = {(r["repository"], r["entries"][0]) for r in reviews if "versions" in r}
    for row in result["lesson_reviews"]:
        if (row["repository"], row["entry"]) in mixed:
            row["suggestion"] = "separate versions before evaluating"
    return {"repository": repository, "first_build_days": days, "memory_reviews": reviews, **result}


def main() -> None:
    """Emit cohort counts and metrics without ticket descriptions, findings or logs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument(
        "--run-logs", type=Path, help="Local runs directory for optional input/output splits"
    )
    parser.add_argument(
        "--rates",
        type=Path,
        help="Scenario rates by exact model in USD per million input and output tokens",
    )
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--scope", choices=("full", "reached", "fast"), default="full")
    parser.add_argument("--compare-prompts", nargs=2, metavar=("BASELINE", "CANDIDATE"))
    parser.add_argument("--lesson-rules", type=Path, help="Map lesson IDs to stable review rules")
    args = parser.parse_args()
    versions = args.compare_prompts
    if versions and (versions[0] == versions[1] or {"unknown", "custom"} & set(versions)):
        parser.error("Choose two distinct built-in template versions")
    try:
        if args.rates and not args.run_logs:
            parser.error("--rates requires --run-logs")
        rates = RATES.validate_json(args.rates.read_bytes()) if args.rates else {}
        lessons = (
            json.loads(args.lesson_rules.read_text(encoding="utf-8")) if args.lesson_rules else {}
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if not isinstance(lessons, dict) or not all(isinstance(v, str) and v for v in lessons.values()):
        parser.error("Expected a JSON object mapping lesson IDs to rule names")
    if not 1 <= args.days <= MAX_DAYS:
        parser.error(f"--days must be between 1 and {MAX_DAYS}")
    result = asyncio.run(
        baseline(args.repository, args.days, args.scope, lessons, args.run_logs, rates=rates)
    )
    if versions:
        result["experiment"] = {
            "baseline": versions[0],
            "candidate": versions[1],
            "comparisons": comparisons(result["prompts"], (versions[0], versions[1])),
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

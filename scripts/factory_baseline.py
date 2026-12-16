"""Read-only aggregates for tickets whose first Build started within the selected period."""

import argparse
import asyncio
import json
from typing import Any

from build_outcomes import compare
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from ticket_evidence import report

from code_factory.platform.config import load_settings
from code_factory.platform.db import create_engine

MAX_DAYS = 366


async def baseline(repository: str, days: int, scope: str) -> dict[str, Any]:
    """Keep the cohort, attempts and latest observations in one read-only snapshot."""
    engine = create_engine(load_settings())
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            return await cohort(conn, repository, days, scope)
    finally:
        await engine.dispose()


async def cohort(conn: AsyncConnection, repository: str, days: int, scope: str) -> dict[str, Any]:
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
    result = compare(snapshots, scope)
    return {"repository": repository, "first_build_days": days, **result}


def main() -> None:
    """Emit cohort counts and metrics without ticket descriptions, findings or logs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--scope", choices=("full", "reached", "fast"), default="full")
    args = parser.parse_args()
    if not 1 <= args.days <= MAX_DAYS:
        parser.error(f"--days must be between 1 and {MAX_DAYS}")
    print(json.dumps(asyncio.run(baseline(args.repository, args.days, args.scope)), indent=2))


if __name__ == "__main__":
    main()

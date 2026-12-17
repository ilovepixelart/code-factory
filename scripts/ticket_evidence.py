"""Print a read-only JSON evidence report for one repository and ticket."""

import argparse
import asyncio
import json
import re
import sys
from collections import defaultdict
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.platform.config import load_settings
from code_factory.platform.db import create_engine


async def report(conn: AsyncConnection, repository: str, ticket: str) -> dict[str, Any]:
    """Read source records and attribute checks only to recorded producers of their exact commit."""
    if not re.fullmatch(r"CF-[1-9][0-9]{0,17}", ticket):
        raise ValueError("Use a ticket ID such as CF-1")
    params = {"repo": repository, "ticket": ticket, "number": int(ticket[3:])}

    async def rows(query: str) -> list[dict[str, Any]]:
        return [dict(row) for row in (await conn.execute(text(query), params)).mappings()]

    tickets = await rows("""select number, repository, type, title, description, branch, merged
        from tickets where number=:number and repository=:repo and not trashed and not scratch""")
    if not tickets:
        raise ValueError(f"No such ticket in {repository}: {ticket}")
    runs = await rows("""select id, stage, agent, model, started_at, ended_at, settled_at,
        attempt, limited_until,
        exit_code, halted, uncommitted, head, commits, judged_head, log, tokens,
        cost, cost_estimated, memory_digest
        from runs where repository=:repo and ticket_key=:ticket order by started_at,id""")
    producers: dict[str, list[str]] = defaultdict(list)
    for run in runs:
        for commit in dict.fromkeys(run["commits"] or []):
            producers[commit].append(run["id"])
    checks = await rows("""select id, scope, "commit", state, verdict, exit_code, queued_at,
        started_at, finished_at, log_path,
        (select a.data->>'failed_tests_digest' from ticket_activity a
         where a.ticket_number=:number and a.kind='checks' and a.by='board'
           and c.log_path<>'' and a.data->>'log'=c.log_path and a.data->>'commit'=c."commit"
           and coalesce(a.data->>'scope','reached')=c.scope
         order by a.at desc,a.id desc limit 1) as failed_tests_digest from check_runs c
        where repository=:repo and subject=:ticket order by queued_at,id""")
    for check in checks:
        matches = producers.get(check["commit"], [])
        check["producer_run_ids"] = matches
        check["attribution"] = "unknown"
        if matches:
            check["attribution"] = "exact_commit" if len(matches) == 1 else "multiple_producers"
    # Use the observer's derived evidence, never a manually selected column.
    local = await rows("""select f.head, f.observed_at,
        (select v.outcome from review_verdicts v
         where v.ticket_number=f.ticket_number and v.head=f.head
         order by v.at desc,v.id desc limit 1) as outcome
        from stage_facts f join tickets t on t.number=f.ticket_number
        where f.ticket_number=:number and t.repository=:repo and f.branch=t.branch
          and f.branch<>'' and f.known and f.local and f.has_commits and f.head<>''
          and not f.merged and not t.merged
          and not exists (select 1 from ticket_pull_requests p where p.ticket_number=t.number)
          and (select present from evidence_changes e
               where e.ticket_number=t.number and e.stage='review'
               order by e.id desc limit 1)""")
    return {
        "local_review": local[0] if local else None,
        "ticket": tickets[0],
        "documents": await rows("""select name, version, updated_at, updated_by
            from ticket_documents where ticket_number=:number order by name"""),
        "runs": runs,
        "launch_context": await rows("""select at, data from ticket_activity
            where ticket_number=:number and kind='run.started' order by at,id"""),
        "checks": checks,
        "memory_selection": await rows("""select run_id, entry_id, left_out, delivered_at
            from memory_deliveries where repository=:repo and ticket_id=:ticket
            order by delivered_at,run_id,entry_id"""),
        "context_receipts": await rows("""select id, at, kind, data from ticket_activity
            where ticket_number=:number and kind in ('context_formatted','context_search_result')
            order by at,id"""),
        "reviews": await rows("""select id, run_id, head, outcome, reason, at
            from review_verdicts where ticket_number=:number order by at,id"""),
        "findings": await rows("""select id, at, kind, by, data from ticket_activity
            where ticket_number=:number and kind in ('finding','finding.kept','finding.closed')
            order by at,id"""),
        "repair_rounds": await rows("""select id, run_id, head, reason, at
            from fix_rounds where ticket_number=:number order by at,id"""),
        "question_times": await rows("""select created_at, answered_at, withdrawn_at
            from talk_questions where ticket_number=:number order by created_at,id"""),
        "merge_evidence": await rows("""select merged_at, reverted, autonomy
            from metrics_merges where repository=:repo and ticket_id=:ticket
            order by merged_at,commit"""),
        "pull_requests": await rows("""select url, state, opened_at, closed_at, merged_at,
            (select nullif(e.head,'') from delivery_events e
             where e.ticket_number=p.ticket_number and e.url=p.url and e.kind='merged_pull_request'
             order by e.at desc,e.id desc limit 1) as merge_head,
            owner.active_minutes, observed.data->'interventions' as interventions,
            observed.data->'escaped_defects' as escaped_defects from delivery_pull_history p
            left join lateral (
              select a.data from ticket_activity a where a.ticket_number=p.ticket_number
              and a.kind='delivery.observed' and a.by='owner:factory' and a.data->>'pull_url'=p.url
              order by a.at desc,a.id desc limit 1
            ) observed on true
            left join factory_owner_time owner on owner.pull_url=p.url and owner.ticket_id=:ticket
            where repository=:repo and ticket_number=:number
            order by opened_at,url"""),
    }


async def read(repository: str, ticket: str) -> dict[str, Any]:
    """Read a consistent snapshot without modifying factory state."""
    engine = create_engine(load_settings())
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            return await report(conn, repository, ticket)
    finally:
        await engine.dispose()


def main() -> int:
    """Write the requested report to standard output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("ticket")
    args = parser.parse_args()
    try:
        result = asyncio.run(read(args.repository, args.ticket))
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    json.dump(result, sys.stdout, default=str, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

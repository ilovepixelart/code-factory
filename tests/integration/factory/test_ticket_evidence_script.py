"""Ticket evidence keeps lost checks and unattributed heads distinct from build failures."""

import json
from pathlib import Path
from runpy import run_path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/ticket_evidence.py"


async def test_ticket_report_keeps_exact_and_unknown_producers(
    connection: AsyncConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = run_path(str(SCRIPT))["report"]
    number = await connection.scalar(
        text("""insert into tickets(repository,title)
        values ('trial','Add a receipt') returning number""")
    )
    ticket = f"CF-{number}"
    await connection.execute(
        text("""insert into runs
        (id,ticket_key,repository,stage,started_at,exit_code,head,commits)
        values ('builder',:ticket,'trial','build',now() - interval '1 hour',
                0,'base',ARRAY['built']),
               ('foreign',:ticket,'another','build',now(),0,'base',ARRAY['unknown'])"""),
        {"ticket": ticket},
    )
    await connection.execute(
        text("""insert into check_runs
        (repository,subject,scope,"commit",state,verdict,contained,owner,requested_by,queued_at,beat_at)
        values ('trial',:ticket,'reached','built','finished','failed',
                'none','board','test',now(),now()),
               ('trial',:ticket,'reached','unknown','lost',null,'none','board','test',now(),now())"""),
        {"ticket": ticket},
    )
    await connection.execute(
        text("""insert into ticket_activity(ticket_number, at, kind, data)
            values (:number, now(), 'context_formatted', '{"run_id":"builder"}'),
                   (:number, now(), 'run.started', '{"harness":"claude"}')"""),
        {"number": number},
    )
    await connection.execute(
        text("""insert into delivery_pull_history
            (url, ticket_number, repository, state, opened_at, merged_at)
            values ('pr1', :number, 'trial', 'merged', now(), now() + interval '1 hour')"""),
        {"number": number},
    )
    await connection.execute(
        text("""insert into factory_owner_time
            (ticket_id, pull_url, active_minutes, hourly_rate_usd)
            values (:ticket, 'pr1', 15, 50)"""),
        {"ticket": ticket},
    )
    await connection.execute(
        text("""insert into ticket_activity(ticket_number, at, kind, by, data)
            values (:number,now(),'delivery.observed','owner:factory',
            '{"pull_url":"pr1", "interventions": 0, "escaped_defects": 2}')"""),
        {"number": number},
    )
    result = await report(connection, "trial", ticket)
    compare = run_path(str(SCRIPT.with_name("build_outcomes.py")))["compare"]
    benchmark = compare([json.loads(json.dumps(result, default=str))], "reached")
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    cohort = run_path(str(SCRIPT.with_name("factory_baseline.py")))["cohort"]
    direct = await cohort(connection, "trial", 90, "reached", {"a": "refund"})
    assert direct["tickets"] == 1
    assert direct["weekly"] == benchmark["weekly"]
    assert direct["delivery"] == benchmark["delivery"]
    assert "Add a receipt" not in json.dumps(direct)
    assert benchmark["delivery"][0]["median_owner_minutes"] == 15
    assert benchmark["delivery"][0]["autonomous_rate"] == 1
    assert benchmark["delivery"][0]["escaped_defect_rate"] == 1
    assert benchmark["weekly"][0]["failed"] == 1
    assert [row["data"] for row in result["context_receipts"]] == [{"run_id": "builder"}]
    assert [row["data"] for row in result["launch_context"]] == [{"harness": "claude"}]
    failed, lost = result["checks"]
    assert (failed["verdict"], failed["producer_run_ids"]) == ("failed", ["builder"])
    assert (lost["state"], lost["verdict"], lost["attribution"]) == ("lost", None, "unknown")
    assert [run["exit_code"] for run in result["runs"]] == [0]
    with pytest.raises(ValueError, match="No such ticket"):
        await report(connection, "another", ticket)


async def test_local_review_requires_observed_head_and_separate_verdict(
    connection: AsyncConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    cohort = run_path(str(SCRIPT.with_name("factory_baseline.py")))["cohort"]
    number = await connection.scalar(
        text("""insert into tickets(repository,title,branch)
        values ('local','Example','topic') returning number""")
    )
    params = {"number": number, "ticket": f"CF-{number}"}

    async def local() -> dict[str, object]:
        data = await cohort(connection, "local", 90, "reached")
        assert data["efficiency"]["merged"] == 0
        return dict(data["efficiency"]["local_review"])

    for query in (
        """insert into runs(id,ticket_key,repository,stage,started_at,ended_at,cost,commits)
        values ('builder',:ticket,'local','build',now()-interval '1 hour',now(),0,ARRAY['tip'])""",
        """insert into stage_facts(ticket_number,branch,known,local,has_commits,head,observed_at)
        values (:number,'topic',true,true,true,'tip',now())""",
        """insert into check_runs
        (repository,subject,scope,"commit",state,verdict,contained,owner,requested_by,queued_at,beat_at)
        values ('local',:ticket,'reached','tip','finished','passed',
                'none','board','test',now(),now())""",
        """insert into review_verdicts(ticket_number,head,outcome,at)
        values (:number,'old','passed',now())""",
    ):
        await connection.execute(text(query), params)
    assert (await local())["ready"] == 0
    await connection.execute(
        text("""insert into evidence_changes(ticket_number,stage,present,at)
        values (:number,'review',true,now())"""),
        params,
    )
    assert (await local())["checked"] == 1
    assert (await local())["passed"] == 0
    await connection.execute(
        text("""insert into review_verdicts(ticket_number,head,outcome,at)
        values (:number,'tip','passed',now())"""),
        params,
    )
    assert (await local())["passed"] == 1
    assert (await local())["median_spend_to_date_usd"] == 0
    full = await cohort(connection, "local", 90, "full")
    assert full["efficiency"]["local_review"]["checked"] == 0
    await connection.execute(
        text("""insert into review_verdicts(ticket_number,head,outcome,at)
        values (:number,'tip','returned',now())"""),
        params,
    )
    assert (await local())["passed"] == 0
    await connection.execute(
        text("""insert into check_runs
        (repository,subject,scope,"commit",state,verdict,contained,owner,requested_by,queued_at,beat_at)
        values ('local',:ticket,'reached','tip','finished','failed',
                'none','board','test',now(),now())"""),
        params,
    )
    assert (await local())["checked"] == 0
    await connection.execute(
        text("update stage_facts set known=false where ticket_number=:number"), params
    )
    assert (await local())["ready"] == 0

"""Ticket evidence keeps lost checks and unattributed heads distinct from build failures."""

from pathlib import Path
from runpy import run_path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/ticket_evidence.py"


async def test_ticket_report_keeps_exact_and_unknown_producers(connection: AsyncConnection) -> None:
    report = run_path(str(SCRIPT))["report"]
    number = await connection.scalar(
        text("""insert into tickets(repository,title)
        values ('trial','Add a receipt') returning number""")
    )
    ticket = f"CF-{number}"
    await connection.execute(
        text("""insert into runs
        (id,ticket_key,repository,stage,started_at,exit_code,head,commits)
        values ('builder',:ticket,'trial','build',now(),0,'base',ARRAY['built']),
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
    result = await report(connection, "trial", ticket)
    assert [row["data"] for row in result["context_receipts"]] == [{"run_id": "builder"}]
    assert [row["data"] for row in result["launch_context"]] == [{"harness": "claude"}]
    failed, lost = result["checks"]
    assert (failed["verdict"], failed["producer_run_ids"]) == ("failed", ["builder"])
    assert (lost["state"], lost["verdict"], lost["attribution"]) == ("lost", None, "unknown")
    assert [run["exit_code"] for run in result["runs"]] == [0]
    with pytest.raises(ValueError, match="No such ticket"):
        await report(connection, "another", ticket)

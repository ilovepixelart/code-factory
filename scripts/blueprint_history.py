"""Replay bug-fix selection on local history and print only aggregate intervention counts."""

import argparse
import asyncio
import json
from collections.abc import Sequence
from typing import NamedTuple

import asyncpg

from code_factory.checks.rules.blueprints import select_blueprint
from code_factory.platform.config import load_settings
from code_factory.platform.db.engine import connection_url


class Outcome(NamedTuple):
    """One ticket with a recorded run. No ticket text is needed."""

    kind: str
    labels: list[str]
    asked: bool
    answered: bool
    merged: bool
    checked: bool


QUERY = """
SELECT t.type, t.labels,
       EXISTS (SELECT FROM talk_questions q WHERE q.ticket_number = t.number),
       EXISTS (SELECT FROM talk_questions q JOIN talk_question_answers a ON a.question_id=q.id
               WHERE q.ticket_number=t.number AND (a.by='owner' OR a.by LIKE 'owner:%')),
       t.merged,
       EXISTS (SELECT FROM ticket_activity a WHERE a.ticket_number = t.number
               AND a.kind = 'checks' AND a.data->>'exit_code' = '0')
FROM tickets t WHERE EXISTS (SELECT FROM runs r WHERE r.ticket_id = t.number)
"""


def summarize(history: Sequence[Outcome], label: str) -> dict[str, int | float | None]:
    """Historical intervention proxy, counted once per ticket regardless of retries."""
    entries = [("bug-fix", label, "regression")]
    matched = [row for row in history if select_blueprint(row.kind, row.labels, entries, "checks")]
    asked = sum(row.asked for row in matched)
    answered = sum(row.answered for row in matched)
    return {
        "tickets_with_runs": len(history),
        "matched": len(matched),
        "with_questions": asked,
        "with_owner_answer": answered,
        "owner_answer_rate": round(answered / len(matched), 4) if matched else None,
        "question_rate": round(asked / len(matched), 4) if matched else None,
        "with_passing_check": sum(row.checked for row in matched),
        "merged": sum(row.merged for row in matched),
    }


async def history() -> list[Outcome]:
    """Use a read-only transaction against the local configured board."""
    settings = load_settings()
    url = connection_url(settings).set(drivername="postgresql")
    if url.host not in {"localhost", "127.0.0.1", "::1"} or url.query:
        msg = "historical replay requires a local PostgreSQL board"
        raise ValueError(msg)
    conn = await asyncpg.connect(
        url.render_as_string(hide_password=False),
        server_settings={"search_path": settings.db_schema},
        command_timeout=15,
    )
    try:
        async with conn.transaction(readonly=True):
            return [Outcome(*row) for row in await conn.fetch(QUERY)]
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="*")
    args = parser.parse_args()
    print(json.dumps(summarize(asyncio.run(history()), args.label)))

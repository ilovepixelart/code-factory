"""Delivery and scorer fixtures for the improvement lifecycle browser test."""

import asyncio
import os
import re
import sys

import asyncpg

from database_guard import assert_test_database


async def main(action: str) -> None:
    url = os.environ["CODE_FACTORY_DATABASE_URL"]
    schema = os.environ["CODE_FACTORY_DB_SCHEMA"]
    assert_test_database(url)
    if not re.fullmatch(r"e2e_[0-9a-f]{12}", schema):
        raise ValueError("expected disposable browser schema")
    db = await asyncpg.connect(
        url.replace("+asyncpg", "", 1), server_settings={"search_path": schema}
    )
    try:
        async with db.transaction():
            if action == "seed":
                failure = await db.fetchval("""
                    INSERT INTO eval_judgements
                        (repository, session_id, kind, at, scorer, answer, started_by)
                    VALUES ('sample', 'browser', 'answer', now(), 'review', 'no', 'owner')
                    RETURNING id
                """)
                await db.execute("""
                    INSERT INTO delivery_pull_history
                        (url, ticket_number, repository, state, opened_at)
                    SELECT 'https://github.com/sample/browser/pull/' || n, 1, 'sample', 'open',
                        now() + n * interval '1 second' FROM generate_series(1,22) n
                """)
                await db.execute(
                    """
                    INSERT INTO eval_improvement_links (failure_id, pull_url)
                    SELECT $1, 'https://github.com/sample/browser/pull/' || n
                    FROM generate_series(1,20) n
                """,
                    failure,
                )
                sys.stdout.write(str(failure))
            else:
                await db.execute(
                    """
                    UPDATE delivery_pull_history SET state='merged', merged_at=now()
                    WHERE url = $1
                """,
                    f"https://github.com/sample/browser/pull/{int(action)}",
                )
                await db.execute(
                    "SELECT pg_notify('factory_live_' || md5(current_schema()), "
                    """'{"type":"views","group":"archive"}')"""
                )
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))

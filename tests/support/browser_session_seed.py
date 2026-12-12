"""Record dated browser-test hook events through the session capture service."""

import asyncio
import json
import os
import re
import sys

from code_factory.app import build_resources
from code_factory.platform.config import Settings
from code_factory.platform.runtime import running
from code_factory.sessions.service import SessionService
from database_guard import assert_test_database


async def main() -> None:
    assert_test_database(os.environ["CODE_FACTORY_DATABASE_URL"])
    if re.fullmatch(r"e2e_[0-9a-f]{12}", os.environ["CODE_FACTORY_DB_SCHEMA"]) is None:
        raise SystemExit("expected a browser test schema")
    settings = Settings(_env_file=None)
    resources = build_resources(settings)
    seed = json.load(sys.stdin)
    async with running(resources):
        sessions = SessionService(resources.uow, state_dir=settings.state_dir)
        for event in seed["events"]:
            at = seed["begin"] + event.pop("at", 0)
            await sessions.capture({"session_id": seed["id"], **event}, at)
        await sessions.ingest_once(wait=True)


if __name__ == "__main__":
    asyncio.run(main())

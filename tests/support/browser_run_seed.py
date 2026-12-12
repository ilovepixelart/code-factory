"""Insert recorded agent runs into a disposable browser-test schema."""

import asyncio
import json
import os
import re
import sys

from code_factory.app import build_resources
from code_factory.platform.config import Settings
from code_factory.platform.runtime import running
from code_factory.runs.models import Run
from code_factory.runs.repository.runs import RunRepository
from database_guard import assert_test_database


async def main() -> None:
    assert_test_database(os.environ["CODE_FACTORY_DATABASE_URL"])
    if re.fullmatch(r"e2e_[0-9a-f]{12}", os.environ["CODE_FACTORY_DB_SCHEMA"]) is None:
        raise SystemExit("expected a browser test schema")
    settings = Settings(_env_file=None)
    resources = build_resources(settings)
    async with running(resources), resources.uow() as session:
        runs = RunRepository(session)
        if len(sys.argv) == 2:
            records = await runs.for_ticket(int(sys.argv[1]))
            fields = {"agent", "exit_code", "halted", "tokens", "looping", "id"}
            sys.stdout.write(json.dumps([r.model_dump(include=fields) for r in records]))
            return
        for record in json.load(sys.stdin):
            await runs.insert(Run.model_validate(record))


if __name__ == "__main__":
    asyncio.run(main())

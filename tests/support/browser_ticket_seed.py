"""Insert tickets and their activity into a disposable browser-test schema."""

import asyncio
import json
import os
import re
import sys
from datetime import UTC, datetime

from app_lifespan import IDLE_MODULES
from code_factory.app import build_resources, build_services
from code_factory.delivery.models import DeliveryEvent
from code_factory.delivery.repository import DeliveryRepository
from code_factory.platform.config import Settings
from code_factory.platform.runtime import running
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from database_guard import assert_test_database


async def main() -> None:
    assert_test_database(os.environ["CODE_FACTORY_DATABASE_URL"])
    if re.fullmatch(r"e2e_[0-9a-f]{12}", os.environ["CODE_FACTORY_DB_SCHEMA"]) is None:
        raise SystemExit("expected a browser test schema")
    settings = Settings(_env_file=None)
    resources = build_resources(settings)
    async with running(resources):
        tickets = build_services(resources, IDLE_MODULES).get(TicketService)
        for record in json.load(sys.stdin):
            ticket = await tickets.create(
                NewTicket.model_validate(record["fields"]), by="browser-test"
            )
            if branch := record.get("branch"):
                await tickets.set_branch(ticket.id, branch, by="browser-test")
            if record.get("merged"):
                await tickets.set_merged(ticket.id, True, by="browser-test")
            if record.get("archived"):
                await tickets.archive(ticket.id, by="browser-test")
            async with resources.uow() as session:
                for event in record.get("delivery", []):
                    await DeliveryRepository(session).record(
                        DeliveryEvent(
                            ticket_id=ticket.id,
                            kind=event["kind"],
                            url=event["url"],
                            at=datetime.now(UTC),
                            by="browser-test",
                        )
                    )
            sys.stdout.write(f"{ticket.id}\n")


if __name__ == "__main__":
    asyncio.run(main())

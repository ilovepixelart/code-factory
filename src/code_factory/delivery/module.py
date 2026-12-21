"""The `delivery` module as the platform sees it."""

import asyncio
import hashlib
import logging
import os
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime

from code_factory.board.models import ActivityRecord, PullFacts
from code_factory.board.service import CardDelivery
from code_factory.checks.models import PullHead
from code_factory.delivery import tables  # noqa: F401  # puts the tables on Base.metadata
from code_factory.delivery.cli import delivery_command
from code_factory.delivery.models import DeliveryEvent, PassReport
from code_factory.delivery.ports import DeliveryPorts
from code_factory.delivery.routes import router
from code_factory.delivery.service import DeliveryForge, DeliveryService
from code_factory.delivery.service.atlassian import SitePreference
from code_factory.delivery.service.neighbours import (
    ChecksAdapter,
    GitAdapter,
    MergePolicyAdapter,
    PlacesAdapter,
    TicketsAdapter,
)
from code_factory.delivery.tools import register_tools
from code_factory.factory.models import AutonomyClass, PullFact, PullState
from code_factory.git.models import PullRef
from code_factory.metrics.service import MetricsService
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.mcp.atlassian import Atlassian
from code_factory.platform.mcp.custom import CustomServers
from code_factory.platform.mcp.jira_login import JiraLogin
from code_factory.platform.module import Module, Resources
from code_factory.platform.services import Services
from code_factory.team.models import OpenChange
from code_factory.tickets.service import TicketService

logger = logging.getLogger(__name__)
PASS_S = float(os.environ.get("CODE_FACTORY_DELIVERY_SECONDS", "10"))
INTAKE_S = 15.0
PASS_LIMIT_S = 300.0


class GitForge:
    """Git's forge and push screen, asked of delivery when used: delivery is built after git."""

    def __init__(self, services: Services) -> None:
        self._services = services

    def _forge(self) -> DeliveryForge:
        return self._services.get(DeliveryForge)

    async def open_pull(
        self, repository: str, *, branch: str, head: str, base: str, title: str
    ) -> PullRef:
        """The pull request of the branch, opened when there is none."""
        return await self._forge().open_pull(
            repository, branch=branch, head=head, base=base, title=title
        )

    async def merge(self, ticket_id: str, ref: PullRef, head: str) -> None:
        """Record the pinned landing and use the board's owner merge."""
        await self._services.get(DeliveryService).land(ticket_id, ref.url, head)

    async def held(self, repository: str, branch: str, base: str, new: str) -> str | None:
        """Why the push is held by the screen, or `None`."""
        return await self._forge().held(repository, branch, base, new)


class ChecksForge:
    """The checks module's forge, asked of delivery when used: delivery is built after checks."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def post_commit_status(
        self, repository: str, commit: str, state: str, context: str, description: str
    ) -> bool:
        """Post the commit status; whether GitHub took it."""
        forge = self._services.get(DeliveryForge)
        return await forge.post_status(repository, commit, state, context, description)

    async def open_pull_heads(self, repository: str) -> list[PullHead]:
        """The head of each open pull request delivery recorded for the repository's tickets."""
        return [
            PullHead(repository=pull.repository, ticket_id=pull.ticket_id, head=pull.head)
            for pull in await self._services.get(DeliveryService).open_pulls()
            if pull.repository == repository and pull.head
        ]


_NUMBER = re.compile(r"/pull/(\d+)$")


class DeliveredPulls:
    """Pull requests the board recorded."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def in_range(self, since: float, until: float) -> list[PullFact]:
        """Pull requests opened or merged in `[since, until)`."""
        history = await self._services.get(DeliveryService).history(
            datetime.fromtimestamp(since, UTC), datetime.fromtimestamp(until, UTC)
        )
        titles = await self._services.get(TicketService).titles(
            sorted({h.ticket_id for h in history})
        )
        merged = sorted({h.ticket_id for h in history if h.merged_at is not None})
        authors = await self._services.get(MetricsService).pull_autonomy(merged) if merged else {}
        facts = []
        for h in history:
            match = _NUMBER.search(h.url)
            number = int(match.group(1)) if match else 0
            author = authors.get((h.repository, h.ticket_id, number)) if number else None
            facts.append(
                PullFact(
                    url=h.url,
                    repository=h.repository,
                    number=number,
                    autonomy=AutonomyClass(author) if author is not None else AutonomyClass.UNKNOWN,
                    ticket_id=h.ticket_id,
                    title=titles.get(h.ticket_id, h.ticket_id),
                    opened_at=h.opened_at.timestamp(),
                    state=PullState(h.state or "open"),
                    merged_at=h.merged_at.timestamp() if h.merged_at else None,
                    closed_at=h.closed_at.timestamp() if h.closed_at else None,
                    first_review_at=h.first_review_at.timestamp() if h.first_review_at else None,
                    changed_lines=h.changed_lines,
                    ticket_pulls=h.ticket_pulls,
                    ticket_ends=tuple(end.timestamp() for end in h.ticket_ends),
                )
            )
        return facts

    async def merged_ticket(self, url: str) -> str | None:
        """Return the canonical ticket ID for a recorded merge."""
        return await self._services.get(DeliveryService).merged_ticket(url)


def _event(event: DeliveryEvent) -> ActivityRecord:
    data = event.model_dump(exclude={"id", "ticket_id", "kind", "at"})
    data["retry_at"] = None if event.retry_at is None else event.retry_at.timestamp()
    return ActivityRecord(kind=event.kind, at=event.at.timestamp(), data=data)


class CardDeliveryAdapter:
    """`CardDelivery` over the delivery service's records."""

    def __init__(self, delivery: DeliveryService) -> None:
        self._delivery = delivery

    async def source_url(self, repository: str, source: str) -> str:
        """Current external URL for a ticket source, falling back to its original value."""
        return await self._delivery.source_url(repository, source)

    async def pulls(self, ticket_ids: Sequence[str]) -> dict[str, PullFacts]:
        """The recorded pull request of each ticket that has one."""
        found = await self._delivery.pulls(list(ticket_ids))
        return {i: PullFacts.model_validate(pull.as_card()) for i, pull in found.items()}

    async def open_changes(self, repositories: set[str]) -> dict[str, list[OpenChange]]:
        """Group recorded open pull files for the board."""
        changes: dict[str, list[OpenChange]] = {}
        for repo, ticket, paths in await self._delivery.open_paths(repositories):
            changes.setdefault(repo, []).append(
                OpenChange(ticket_id=ticket, label=ticket, files=tuple(paths))
            )
        return changes

    async def events(self, ticket_ids: Sequence[str]) -> dict[str, list[ActivityRecord]]:
        """Each ticket's delivery records, oldest first."""
        found = await self._delivery.events(list(ticket_ids))
        return {i: [_event(e) for e in events] for i, events in found.items()}


def _provide(services: Services, resources: Resources) -> None:
    settings = resources.settings
    profile = hashlib.sha256(
        repr(
            (settings.state_dir, settings.factory_id, settings.database_target, settings.db_schema)
        ).encode()
    ).hexdigest()[:24]
    login = JiraLogin(profile, settings.base_url, settings.atlassian_site)
    services.add(JiraLogin, login)
    services.add(CustomServers, CustomServers(settings.state_dir / "mcp" / profile))
    services.add(
        Atlassian,
        Atlassian(
            settings.atlassian_site,
            settings.atlassian_repository,
            settings.atlassian_email,
            login,
            preference=SitePreference(resources.uow, profile),
        ),
    )
    ports = DeliveryPorts(
        tickets=TicketsAdapter(services),
        git=GitAdapter(services),
        checks=ChecksAdapter(services),
        places=PlacesAdapter(services),
        policy=MergePolicyAdapter(services),
    )
    delivery = DeliveryService(resources.uow, ports, engine=resources.engine)
    services.add(DeliveryService, delivery)
    services.add(DeliveryForge, DeliveryForge(resources.uow, ports, engine=resources.engine))
    services.add(CardDelivery, CardDeliveryAdapter(delivery))


async def _loop(
    name: str, every: float, work: Callable[[], Awaitable[object]], tasks: BackgroundTasks
) -> None:
    report = tasks.report(name)
    while True:
        try:
            async with asyncio.timeout(PASS_LIMIT_S):
                result = await work()
        except (CodeFactoryError, OSError) as error:
            logger.warning("delivery: %s failed: %s", name.removeprefix("delivery-"), error)
            report((type(error).__name__,))
        else:
            report(result.failed_steps if isinstance(result, PassReport) else ())
        await asyncio.sleep(max(every, 2.0))


def _background(services: Services, tasks: BackgroundTasks) -> None:
    delivery = services.get(DeliveryService)
    tasks.start("delivery-pass", lambda: _loop("delivery-pass", PASS_S, delivery.run_pass, tasks))
    tasks.start(
        "delivery-intake", lambda: _loop("delivery-intake", INTAKE_S, delivery.poll_intake, tasks)
    )


module = Module(
    name="delivery",
    register_tools=register_tools,
    provide=_provide,
    commands=(delivery_command,),
    background=_background,
    router=router,
)

"""What the delivery service's parts share: the unit of work, the ports, gh and the clock."""

import asyncio
import logging
import re
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from typing import Any
from weakref import WeakValueDictionary

from code_factory.delivery.adapters.cloud_reviews import cloud_reviews
from code_factory.delivery.adapters.gh import GhResult, GhRunner
from code_factory.delivery.models import DeliveryEvent, PullReading, PullView
from code_factory.delivery.ports import DeliveryPorts
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.rules import reduce_pull
from code_factory.platform.db import AsyncEngine, UnitOfWork, try_session_lock
from code_factory.platform.errors import (
    DatabaseBusyError,
    DatabaseUnavailableError,
    NotFoundError,
    UnavailableError,
)
from code_factory.platform.text.git_host import GitHost, HostedRepository, hosted_repository
from code_factory.repositories.service import UntrackedRepositoryError

logger = logging.getLogger(__name__)

PULL_FIELDS = (
    "url,state,reviewDecision,headRefOid,baseRefName,isDraft,mergeable,mergeStateStatus,"
    "title,statusCheckRollup,reviews,additions,deletions,changedFiles,files,createdAt,updatedAt,mergedAt"
)
SHIELD_S = 5.0


def utc_now() -> datetime:
    """Now, in UTC."""
    return datetime.now(UTC)


@contextmanager
def delivery_attempt(operation: str, repository: str, ticket: str = "") -> Generator[None]:
    """Defer an unavailable item while letting a shared database failure reach the pass."""
    try:
        yield
    except DatabaseBusyError, DatabaseUnavailableError:
        raise
    except UntrackedRepositoryError:
        # Historical tickets and sample data can precede a local checkout.
        # Keep retrying on each pass without repeating a warning on every poll.
        logger.debug(
            "delivery: %s waiting for a registered checkout of %r",
            operation,
            repository,
            extra={"ticket_id": ticket, "repository": repository},
        )
    except (UnavailableError, NotFoundError) as error:
        logger.warning(
            "delivery: %s deferred for %s: %s",
            operation,
            ticket or repository,
            error,
            extra={"ticket_id": ticket, "repository": repository},
        )


class Collaborators:
    """The parts of `DeliveryService` read these."""

    def __init__(
        self,
        uow: UnitOfWork,
        ports: DeliveryPorts,
        gh: GhRunner | None = None,
        *,
        engine: AsyncEngine | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow = uow
        self._ports = ports
        self._gh = gh or GhRunner()
        self._clock = clock
        self._engine = engine
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._owner_holds: dict[str, tuple[str, str]] = {}

    @asynccontextmanager
    async def _exclusive(self, key: str) -> AsyncGenerator[None]:
        async with self._locks.setdefault(key, asyncio.Lock()):
            if self._engine is None:
                yield
                return
            async with try_session_lock(self._engine, f"delivery/{key}") as acquired:
                if not acquired:
                    raise UnavailableError("another Factory is already handling this delivery")
                yield

    async def _cloud_repo(self, repository: str) -> HostedRepository | None:
        origin = (await self._ports.git.remote_url(repository) or "").strip()
        remote = hosted_repository(origin)
        # Git treats a colon before the first slash as an SSH remote, including host:/path.
        local = origin.startswith("file://") or re.match(r"^[A-Za-z]:[/\\]", origin)
        if remote is None and not local and re.match(r"^[^/\\:]+:", origin):
            raise UnavailableError("hosted delivery is unavailable for this Git origin")
        return remote if remote and remote.host != GitHost.GITHUB else None

    @staticmethod
    async def _cloud_reading(remote: HostedRepository, url: str) -> PullReading | None:
        number = remote.review_number(url)
        if number is None:
            return None
        async with cloud_reviews(remote) as reviews:
            return (await reviews.read(number)).reading

    async def _host_reading(self, repository: str, url: str) -> PullReading | None:
        if remote := await self._cloud_repo(repository):
            return await self._cloud_reading(remote, url)
        answer = await self._gh_json(repository, ["pr", "view", url, "--json", PULL_FIELDS])
        if not isinstance(answer, dict) or answer.get("url") != url:
            return None
        return reduce_pull(answer)

    async def _gh_in(self, repository: str, argv: list[str]) -> GhResult:
        return await self._gh.run(await self._ports.places.root(repository), argv)

    async def _gh_json(self, repository: str, argv: list[str]) -> Any:  # noqa: ANN401  # gh's JSON
        return await self._gh.run_json(await self._ports.places.root(repository), argv)

    async def _record(self, event: DeliveryEvent) -> bool:
        """Append an event in its own short transaction, shielded: the effect already happened."""

        async def write() -> bool:
            async with self._uow() as session:
                return await DeliveryRepository(session).record(event)

        return await asyncio.wait_for(asyncio.shield(write()), SHIELD_S)

    async def _pull_of(self, ticket_id: str) -> PullView | None:
        async with self._uow() as session:
            return (await DeliveryRepository(session).pulls([ticket_id])).get(ticket_id)

    async def _events_of(self, ticket_id: str) -> list[DeliveryEvent]:
        async with self._uow() as session:
            return (await DeliveryRepository(session).events([ticket_id])).get(ticket_id, [])

    async def _read_pull(  # noqa: PLR0913  # host freshness and stored shipment are separate guards
        self,
        ticket_id: str,
        repository: str,
        url: str,
        *,
        shipped_head: str = "",
        expected_head: str | None = None,
        require_host_head: bool = True,
    ) -> PullView | None:
        """Ask GitHub for the pull request and store what it says."""
        reading = await self._host_reading(repository, url)
        if reading is None:
            return None
        expected = shipped_head or (expected_head if require_host_head else None)
        if bool(expected) and reading.head != expected:
            return None
        return await self.record_reading(
            ticket_id,
            repository,
            url,
            reading,
            shipped_head=shipped_head,
            expected_head=expected_head,
        )

    async def record_reading(  # noqa: PLR0913  # distinguish importing from guarding a head
        self,
        ticket_id: str,
        repository: str,
        url: str,
        reading: PullReading,
        *,
        shipped_head: str = "",
        expected_head: str | None = None,
    ) -> PullView | None:
        """Store a pull reading and optionally import the commit it was shipped with."""
        async with self._uow() as session:
            repo = DeliveryRepository(session)
            recorded = await repo.record_pull(
                ticket_id, repository, url, reading, self._clock(), expected_head=expected_head
            )
            if not recorded:
                return None
            if shipped_head:
                await repo.set_shipped(ticket_id, shipped_head)
        await self._ports.tickets.record_pull(ticket_id, url, reading.state)
        return await self._pull_of(ticket_id)

    async def import_opened(self, ticket_id: str, url: str, head: str, at: datetime) -> bool:
        """Record that the pull request was opened with `head` at `at`, and not at the clock.

        For a pull request opened before the board held it; shipping records its own. False when
        the opening is already recorded.
        """
        event = DeliveryEvent(ticket_id=ticket_id, kind="pull_request", url=url, head=head, at=at)
        return await self._record(event)

    async def _open_pulls(self) -> list[PullView]:
        async with self._uow() as session:
            return await DeliveryRepository(session).open_pulls()

    def _event(self, ticket_id: str, kind: str, **fields: object) -> DeliveryEvent:
        values: dict[str, object] = {"ticket_id": ticket_id, "kind": kind, "at": self._clock()}
        return DeliveryEvent.model_validate(values | fields)

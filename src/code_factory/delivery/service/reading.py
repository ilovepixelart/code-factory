"""What delivery shows: pull requests, events and why a merge waits."""

from datetime import datetime

from code_factory.delivery.adapters.cloud_reviews import GitLabReviews, cloud_reviews
from code_factory.delivery.adapters.diagnostics import hosted_failure
from code_factory.delivery.adapters.gitlab_diagnostics import gitlab_failure
from code_factory.delivery.models import DeliveryEvent, PullHistory, PullView
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.service.base import Collaborators, logger
from code_factory.platform.errors import CodeFactoryError, StaleDispatchError, UnavailableError


class ReadingMixin(Collaborators):
    """Reads of the delivery tables."""

    async def pull(self, ticket_id: str) -> PullView | None:
        """The ticket's recorded pull request."""
        return await self._pull_of(ticket_id)

    async def conflict_base(self, ticket_id: str, head: str) -> str:
        """Read the current target from the forge before dispatching a conflict repair."""
        pull = await self._pull_of(ticket_id)
        if pull is None:
            raise StaleDispatchError("The ticket no longer has a pull request to repair.")
        live = await self._host_reading(pull.repository, pull.url)
        if live is None or not live.base:
            raise UnavailableError("Cannot read the PR target. Check board forge access.")
        if live.head != head or live.state != "open" or not live.conflict:
            raise StaleDispatchError("The pull request changed before conflict repair could start.")
        if not pull.conflict:
            updated = await self.record_reading(
                ticket_id, pull.repository, pull.url, live, expected_head=head
            )
            if updated is None:
                raise StaleDispatchError("The recorded pull changed before conflict repair.")
        return live.base

    async def failed_job_evidence(self, ticket_id: str, head: str) -> str | None:
        """Read hosted diagnostics only when dispatching a repair for this failed PR head."""
        pull = await self._pull_of(ticket_id)
        if (
            not pull
            or pull.state != "open"
            or pull.head != head
            or (pull.other_ci or pull.ci) != "failed"
        ):
            return None
        try:
            if remote := await self._cloud_repo(pull.repository):
                number = remote.review_number(pull.url)
                if number is None:
                    return None
                async with cloud_reviews(remote) as reviews:
                    if isinstance(reviews, GitLabReviews):
                        return await gitlab_failure(reviews, number, head)
                    return None
            root = await self._ports.places.root(pull.repository)
            return await hosted_failure(self._gh, root, pull.url, head)
        except CodeFactoryError:
            logger.warning(
                "delivery: hosted check evidence unavailable for %s at %.12s", ticket_id, head
            )
            return None

    async def source_url(self, repository: str, source: str) -> str:
        """Current external URL for a ticket source, falling back to its original value."""
        async with self._uow() as session:
            return await DeliveryRepository(session).source_url(repository, source)

    async def pulls(self, ids: list[str]) -> dict[str, PullView]:
        """The recorded pull requests of the tickets, by id; one query."""
        async with self._uow() as session:
            return await DeliveryRepository(session).pulls(ids)

    async def open_paths(self, repositories: set[str]) -> list[tuple[str, str, list[str]]]:
        """File paths from the latest readings of open pulls in these repositories."""
        async with self._uow() as session:
            return await DeliveryRepository(session).open_paths(repositories)

    async def events(self, ids: list[str]) -> dict[str, list[DeliveryEvent]]:
        """Each ticket's delivery events, oldest first; one query."""
        async with self._uow() as session:
            return await DeliveryRepository(session).events(ids)

    async def pushed_head(self, ticket_id: str) -> str | None:
        """The head of the open pull request, `None` without one."""
        pull = await self._pull_of(ticket_id)
        return pull.head if pull and pull.state == "open" and pull.head else None

    async def open_pulls(self) -> list[PullView]:
        """Every recorded open pull request."""
        async with self._uow() as session:
            return await DeliveryRepository(session).open_pulls()

    async def history(self, since: datetime, until: datetime) -> list[PullHistory]:
        """The pull requests that opened or merged in the window."""
        async with self._uow() as session:
            return await DeliveryRepository(session).history(since, until)

    async def merged_ticket(self, url: str) -> str | None:
        """Return the canonical ticket ID for a recorded merge."""
        async with self._uow() as session:
            return await DeliveryRepository(session).merged_ticket(url)

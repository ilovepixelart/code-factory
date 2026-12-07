"""Provider contract for hosted reviews."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Protocol

from code_factory.delivery.models import PullReading


@dataclass(frozen=True)
class HostedReview:
    """A cloud review and the source branch currently under review."""

    number: int
    url: str
    branch: str
    reading: PullReading


class ReviewProvider(Protocol):
    """Operations needed to adopt, open and refresh a hosted review."""

    async def status(self, commit: str, state: str, context: str, description: str) -> None:
        """Report a named check on one source commit."""
        ...

    def opened(self, branch: str = "", base: str = "") -> AsyncGenerator[HostedReview]:
        """Iterate open reviews originating in this repository."""
        ...

    async def find(self, branch: str, base: str) -> HostedReview | None:
        """Find an open review for these source and target branches."""
        ...

    async def create(
        self, branch: str, base: str, title: str, body: str, *, draft: bool = False
    ) -> HostedReview:
        """Open a review for a branch already pushed to the host."""
        ...

    async def read(self, number: int) -> HostedReview:
        """Read a review by its repository-local number."""
        ...

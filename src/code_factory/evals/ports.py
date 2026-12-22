"""What evals reads of other modules, as protocols over its own shapes."""

from collections.abc import Sequence
from typing import Protocol

from code_factory.evals.models import Filed, Scorer


class Places(Protocol):
    """Tracked repositories and their scorers."""

    async def configured(self) -> dict[str, list[Scorer]]:
        """Scorers by tracked repository, in repository and configuration order."""
        ...

    async def scorers(self, repository: str) -> list[Scorer]:
        """The repository's `[[scorers]]`, in file order."""
        ...


class Tickets(Protocol):
    """The tickets a scorer filed."""

    async def filed(self, repositories: Sequence[str]) -> dict[str, list[Filed]]:
        """Scorer tickets for each requested repository, in board order."""
        ...

"""The evals ports over the owning modules' services, resolved from the registry per call."""

from collections.abc import Sequence
from pathlib import Path

from code_factory.evals.models import Filed, Scorer
from code_factory.evals.rules import scorers_of
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.settings.models import ConfigUnjudgedError
from code_factory.settings.service import SettingsService
from code_factory.tickets.service import TicketService


class PlacesAdapter:
    """Repositories and their `[[scorers]]`."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def configured(self) -> dict[str, list[Scorer]]:
        """Load each root once for this request. An unjudged root has no available scorers."""
        records = await self._services.get(RepositoryService).list()
        roots = {r.name: Path(r.path) for r in records}
        configs = await self._services.get(SettingsService).load_many(list(roots.values()))
        found: dict[str, list[Scorer]] = {}
        for name, root in roots.items():
            config = configs[root]
            if isinstance(config, ConfigUnjudgedError):
                continue
            scorers = scorers_of(entry.model_dump() for entry in config.scorers or [])
            if scorers:
                found[name] = scorers
        return found

    async def scorers(self, repository: str) -> list[Scorer]:
        """The scorers of `config.toml`; none while the config cannot be judged."""
        root = await self._services.get(RepositoryService).get(repository)
        try:
            config = await self._services.get(SettingsService).load(Path(root))
        except ConfigUnjudgedError:
            return []
        return scorers_of(entry.model_dump() for entry in config.scorers or [])


class TicketsAdapter:
    """Tickets a scorer filed."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def filed(self, repositories: Sequence[str]) -> dict[str, list[Filed]]:
        """Group only visible scorer filings, including previously merged work."""
        by_repo: dict[str, list[Filed]] = {name: [] for name in repositories}
        sources = await self._services.get(TicketService).filed_sources(repositories, "scorer:")
        for t in sources:
            by_repo[t.repository].append(Filed(source=t.source, open=not t.merged, id=t.id))
        return by_repo

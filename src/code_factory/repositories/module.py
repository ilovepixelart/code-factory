"""The `repositories` module as the platform sees it."""

from collections.abc import Callable
from pathlib import Path

from code_factory.platform.file_changes import watch_files
from code_factory.platform.module import Module, Resources
from code_factory.platform.services import Services
from code_factory.repositories import tables  # noqa: F401  # puts the table on Base.metadata
from code_factory.repositories.service import RepositoryService


def _provide(services: Services, resources: Resources) -> None:
    service = RepositoryService(resources.uow, resources.settings.factory_id)
    services.add(RepositoryService, service)

    async def watch_configs(_ids: tuple[str, ...], changed: Callable[[], None]) -> None:
        files = {Path(repo.path) / ".code-factory/config.toml" for repo in await service.list()}
        await watch_files(files, set(), changed)

    resources.live_watches["config"] = watch_configs


module = Module(name="repositories", provide=_provide)

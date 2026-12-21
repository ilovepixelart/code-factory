"""Reusable repository selections for browsers connected to this workspace."""

import hashlib
import tempfile
from pathlib import Path

import anyio
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from code_factory.platform.errors import BadRequestError, ConflictError, UnavailableError
from code_factory.repositories.service import RepositoryService


class ProjectGroup(BaseModel):
    """Only project names are shared. No briefs, checkout paths or credentials."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^/\\\x00-\x1F]+$")
    repos: list[str] = Field(min_length=2, max_length=32)


class ProjectGroups:
    """Keep workspace groups separate from user repositories and public settings."""

    def __init__(self, state: Path, repositories: RepositoryService) -> None:
        self.folder = state / "project-groups"
        self.repositories = repositories

    def _path(self, name: str) -> Path:
        return self.folder / (hashlib.sha256(name.encode()).hexdigest() + ".json")

    def _read(self) -> list[ProjectGroup]:
        try:
            return sorted(
                (
                    ProjectGroup.model_validate_json(p.read_bytes())
                    for p in self.folder.glob("*.json")
                ),
                key=lambda g: g.name.casefold(),
            )
        except OSError, ValidationError:
            raise UnavailableError("Could not read repository groups") from None

    async def all(self) -> list[ProjectGroup]:
        """Return all workspace selections, including groups with untracked members."""
        return await anyio.to_thread.run_sync(self._read)

    def _store(self, group: ProjectGroup) -> None:
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.folder) as temp:
                temp.write(group.model_dump_json().encode())
                temp.flush()
                self._path(group.name).hardlink_to(temp.name)
        except FileExistsError:
            raise ConflictError("Choose a different group name") from None
        except OSError:
            raise UnavailableError("Could not save repository group") from None

    async def add(self, group: ProjectGroup) -> None:
        """Publish only repositories registered in this workspace."""
        known = await self.repositories.registered_names()
        if len(set(group.repos)) != len(group.repos) or not set(group.repos) <= known:
            raise BadRequestError("Choose distinct tracked repositories")
        await anyio.to_thread.run_sync(self._store, group)

    async def remove(self, name: str) -> None:
        """Forget the selection. Existing tickets are independent."""
        try:
            await anyio.Path(self._path(name)).unlink(missing_ok=True)
        except OSError:
            raise UnavailableError("Could not remove group") from None

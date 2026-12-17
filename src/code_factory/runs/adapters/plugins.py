"""Private, project-scoped snapshots. Never write plugin content into a checkout."""

import hashlib
import re
import tempfile
from pathlib import Path

import anyio
from pydantic import BaseModel, TypeAdapter, ValidationError

from code_factory.platform.errors import BadRequestError, UnavailableError


class Snapshot(BaseModel):
    """The selected Markdown at a fixed Git commit."""

    source: str = ""
    revision: str
    skills: dict[str, str]
    stages: dict[str, list[str]] = {}


class SnapshotStore:
    """Atomic alias files for a single directory."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def read(self) -> dict[str, Snapshot]:
        """Read the current sources in a stable order."""
        try:
            return {
                file.stem: Snapshot.model_validate_json(file.read_bytes())
                for file in sorted(self.directory.glob("*.json"))
            }
        except OSError, ValidationError:
            raise UnavailableError("Cannot read installed plugin skills") from None

    async def installed(self) -> dict[str, Snapshot]:
        """Move snapshot reads off the launch loop."""
        return await anyio.to_thread.run_sync(self.read)

    def save(self, name: str, snapshot: Snapshot | None) -> None:
        """Atomically replace or remove a single selection."""
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
            raise BadRequestError("Use a lowercase source name with letters, digits, - or _")
        target = self.directory / f"{name}.json"
        try:
            if snapshot is None:
                target.unlink()
                return
            self._write(target, snapshot.model_dump_json().encode())
        except FileNotFoundError:
            raise BadRequestError("No such installed plugin source") from None
        except OSError:
            raise UnavailableError("Cannot update installed plugin skills") from None

    @staticmethod
    def _write(target: Path, content: bytes) -> None:
        try:
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete_on_close=False) as temp:
                temp.write(content)
                temp.close()
                Path(temp.name).replace(target)
        except FileNotFoundError:
            raise BadRequestError("No such installed plugin source") from None
        except OSError:
            raise UnavailableError("Cannot update installed plugin skills") from None


class PluginStore(SnapshotStore):
    """Manage one snapshot per local alias for this checkout."""

    def __init__(self, state: Path, project: Path) -> None:
        key = hashlib.sha256(str(project.resolve()).encode()).hexdigest()
        super().__init__(state / "plugin-skills" / key)

    def _ticket(self, ticket: str) -> Path:
        return self.directory / "tickets" / hashlib.sha256(ticket.encode()).hexdigest()

    def selection(self, ticket: str) -> list[str] | None:
        """Missing means inherit project defaults. An empty list disables plugins."""
        try:
            return TypeAdapter(list[str]).validate_json(self._ticket(ticket).read_bytes())
        except FileNotFoundError:
            return None
        except OSError, ValidationError:
            raise UnavailableError("Cannot read ticket skill selection") from None

    def choose(self, ticket: str, paths: list[str] | None) -> None:
        """Update a ticket without modifying the project source list."""
        target = self._ticket(ticket)
        if paths is None:
            target.unlink(missing_ok=True)
        else:
            self._write(target, TypeAdapter(list[str]).dump_json(paths))

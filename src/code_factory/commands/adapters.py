"""The settings file on disk: read, back up, replace only if nobody changed it meanwhile."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import anyio
from filelock import FileLock, Timeout

from code_factory.platform.errors import BadRequestError, ConflictError


async def settings_path(scope: str, project: Path) -> Path:
    """Where Claude Code reads the settings of the scope."""
    if scope == "user":
        home = await anyio.to_thread.run_sync(Path.home)
        return home / ".claude" / "settings.json"
    name = "settings.local.json" if scope == "local" else "settings.json"
    return project / ".claude" / name


def _text_or_none(path: Path) -> str | None:
    return path.read_text() if path.exists() else None


def _write(path: Path, before: str | None, text: str) -> Path | None:
    """Back the old text up, then replace the file through a temporary one; the backup's path."""
    backup = None
    if before is not None:
        with NamedTemporaryFile(
            mode="w", dir=path.parent, prefix=f"{path.name}.bak-", delete=False
        ) as saved:
            backup = Path(saved.name)
            saved.write(before)
    with NamedTemporaryFile(
        mode="w", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as output:
        temporary = Path(output.name)
    try:
        temporary.write_text(text)
        if before is not None:
            temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return backup


def _replace(path: Path, before: str | None, text: str) -> Path | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    msg = f"{path} changed while it was being edited; run the command again"
    try:
        with FileLock(path.with_name(f".{path.name}.lock"), timeout=0):
            if _text_or_none(path) != before:
                raise ConflictError(msg)
            return _write(path, before, text)
    except Timeout as error:
        raise ConflictError(msg) from error


class SettingsFile:
    """One settings file: its text as read, and a replace that refuses a changed file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._read: str | None = None

    async def load(self) -> object:
        """The settings object, `{}` for a missing file; `BadRequestError` for text not JSON."""
        self._read = await anyio.to_thread.run_sync(_text_or_none, self.path)
        if self._read is None or not self._read.strip():
            return {}
        try:
            return json.loads(self._read)
        except json.JSONDecodeError as error:
            msg = f"{self.path} is not JSON: {error}"
            raise BadRequestError(msg) from error

    async def replace(self, settings: object) -> Path | None:
        """Write the settings after backing the old file up; the backup's path."""
        text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
        return await anyio.to_thread.run_sync(_replace, self.path, self._read, text)


async def folder_problem(path: Path) -> str | None:
    """Why `path` cannot be a repository's folder (missing, not a folder); None when it can."""
    found = anyio.Path(path)
    if not await found.exists():
        return "does not exist"
    if not await found.is_dir():
        return "is not a folder"
    return None

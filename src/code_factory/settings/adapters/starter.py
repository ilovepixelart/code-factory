"""Publish a complete new configuration without replacing files or following links."""

import os
from contextlib import suppress
from pathlib import Path
from secrets import token_hex

_FOLDER = ".code-factory"
_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def available(root: Path) -> bool:
    """A missing file is eligible. A link, including a dangling one, is occupied."""
    try:
        folder = os.open(root / _FOLDER, _FLAGS)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        os.stat("config.toml", dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    finally:
        os.close(folder)
    return False


def create(root: Path, text: str) -> None:
    """Publish a new file atomically or fail if the destination exists."""
    parent = os.open(root, _FLAGS)
    try:
        with suppress(FileExistsError):
            os.mkdir(_FOLDER, mode=0o755, dir_fd=parent)
        folder = os.open(_FOLDER, _FLAGS, dir_fd=parent)
    finally:
        os.close(parent)
    try:
        name = f".starter-{token_hex(16)}"
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(text)
            os.link(name, "config.toml", src_dir_fd=folder, dst_dir_fd=folder)
        finally:
            os.unlink(name, dir_fd=folder)
    finally:
        os.close(folder)

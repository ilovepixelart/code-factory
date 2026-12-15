"""An onboarding preview never authorizes replacing an existing config."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from code_factory.settings.adapters import starter


def test_create_is_exclusive_even_if_the_file_appears_after_preview(tmp_path: Path) -> None:
    assert starter.available(tmp_path)
    starter.create(tmp_path, "original")
    assert not starter.available(tmp_path)
    with pytest.raises(FileExistsError):
        starter.create(tmp_path, "replacement")
    folder = tmp_path / ".code-factory"
    assert list(folder.iterdir()) == [folder / "config.toml"]
    assert (folder / "config.toml").read_text() == "original"


def test_neither_a_directory_link_nor_a_dangling_file_link_is_available(tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    folder = tmp_path / ".code-factory"
    folder.symlink_to(other, target_is_directory=True)
    assert not starter.available(tmp_path)
    with pytest.raises(OSError, match=r"\.code-factory"):
        starter.create(tmp_path, "replacement")
    assert not list(other.iterdir())
    folder.unlink()
    folder.mkdir()
    (folder / "config.toml").symlink_to(other / "missing")
    assert not starter.available(tmp_path)
    with pytest.raises(FileExistsError):
        starter.create(tmp_path, "replacement")
    assert not list(other.iterdir())


def test_only_a_confirmed_missing_file_is_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".code-factory").mkdir()
    assert starter.available(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(starter.os, "stat", Mock(side_effect=PermissionError))
        available = starter.available(tmp_path)
    assert not available

"""The formatter may only commit modified Build files in a clean recorded clone."""

from pathlib import Path

import pytest

from code_factory.git.service import GitService
from code_factory.platform.errors import ConflictError
from git_support import commit, git


async def test_format_skips_unmodified_and_dirty_clones_and_only_commits_once(
    service: GitService,
) -> None:
    info = await service.start_worktree("sample", "CF-1")
    tree = Path(info.path)
    base = git(tree, "rev-parse", "HEAD")
    calls = []

    async def write(path: Path) -> None:
        calls.append(path)
        (path / "work.txt").write_text("formatted\n")

    args = ("sample", info.name, info.branch, base, write)
    await service.format_candidate(*args)
    head = commit(tree, "Build", **{"work.txt": "draft\n"})
    (tree / "local").touch()
    await service.format_candidate(*args)
    assert not calls
    (tree / "local").unlink()
    await service.format_candidate(*args)
    await service.format_candidate(*args)
    assert calls == [tree, tree]
    assert git(tree, "rev-parse", "HEAD^") == head
    assert git(tree, "show", "HEAD:work.txt") == "formatted"
    assert not git(tree, "status", "--porcelain")


@pytest.mark.parametrize("action", ["new", "delete", "stage", "other", "head", "branch", "filter"])
async def test_formatter_rejects_unexpected_changes(service: GitService, action: str) -> None:
    info = await service.start_worktree("sample", "CF-1")
    tree = Path(info.path)
    base = commit(tree, "Base", existing="untouched")
    built = commit(tree, "Build", work="draft")

    async def write(path: Path) -> None:
        match action:
            case "new":
                (path / "new").touch()
            case "delete":
                (path / "work").unlink()
            case "stage":
                (path / "work").write_text("changed")
                git(path, "add", "work")
            case "other":
                (path / "existing").write_text("outside scope")
            case "head":
                commit(path, "Moved")
            case "branch":
                git(path, "checkout", "-qb", "replacement")
            case "filter":
                git(path, "config", "filter.example.clean", "cat")

    with pytest.raises(ConflictError):
        await service.format_candidate("sample", info.name, info.branch, base, write)
    if action != "head":
        assert git(tree, "rev-parse", "HEAD") == built

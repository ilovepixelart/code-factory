"""Optional reproducible checkout for offline delivery and recovery trials."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from git_support import ENV, git


@pytest.fixture
def fixed_checkout(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Freeze setup commits only. Runner commits still use their actual timestamps."""
    for key in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setitem(ENV, key, "2024-01-01T00:00:00Z")
    yield
    # The second commit configures the project before the boards start.
    origin = tmp_path / "trial-origin.git"
    if not origin.is_dir():
        origin = tmp_path / "alice/trial-origin.git"
    if origin.is_dir():
        history = git(origin, "rev-list", "--first-parent", "--reverse", "main").splitlines()
        if len(history) >= 2:
            request.node.user_properties.append(("initial", history[1]))

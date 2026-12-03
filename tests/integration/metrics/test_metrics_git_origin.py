"""The origin address: no answer is a fact only when git says there is no GitHub origin."""

from pathlib import Path
from typing import override
from unittest.mock import patch

import pytest
from test_metrics_git_reader import shim

from code_factory.metrics.adapters import GitReader, GitUnavailableError
from code_factory.metrics.service import MetricsService
from git_support import ENV, git, make_repo
from metrics_support import HOUR, NOW, World, at_time, pull_request


async def test_a_repository_with_no_origin_remote_has_no_address(tmp_path: Path) -> None:
    root = make_repo(tmp_path)
    git(root, "remote", "remove", "origin")
    assert await GitReader().origin_web(root) is None


async def test_a_call_over_its_time_is_unavailable_not_an_absent_address(tmp_path: Path) -> None:
    reader = GitReader(str(shim(tmp_path, "sleep 30")), origin_timeout_s=0.3)
    with pytest.raises(GitUnavailableError, match="origin"):
        await reader.origin_web(tmp_path / "repo")


async def test_a_path_that_is_not_a_repository_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(GitUnavailableError, match="origin"):
        await GitReader().origin_web(tmp_path)


class FlakyOrigin(GitReader):
    """The first question to git fails, the next answers."""

    def __init__(self) -> None:
        super().__init__()
        self.asked = 0

    @override
    async def origin_web(self, root: Path) -> str | None:
        self.asked += 1
        if self.asked == 2:  # Refresh resolved the first origin. Fail the first Flow lookup.
            msg = "cannot read the origin of sample: it took more than 10 s"
            raise GitUnavailableError(msg)
        return "https://github.com/o/r"


async def test_a_failed_lookup_of_the_address_is_asked_again_by_the_next_read(
    world: World, root: Path, uow: object
) -> None:
    metrics: MetricsService = world.service(uow, FlakyOrigin())  # ty: ignore[invalid-argument-type]
    pull_request(root, 7, "ticket/cf-1", NOW - HOUR)
    await metrics.refresh()

    [first] = (await metrics.flow()).merged
    [second] = (await metrics.flow()).merged

    assert (first.url, second.url) == (None, "https://github.com/o/r/pull/7")


async def test_retracking_a_name_at_a_new_checkout_reads_its_own_origin(
    metrics: MetricsService, world: World, root: Path, tmp_path: Path
) -> None:
    pull_request(root, 7, "ticket/cf-1", NOW - HOUR)
    git(root, "remote", "set-url", "origin", "git@github.com:o/first.git")
    await metrics.refresh()
    [first] = (await metrics.flow()).merged

    replacement = tmp_path / "replacement" / root.name
    replacement.parent.mkdir()
    git(root, "clone", "-q", str(root), str(replacement))
    git(replacement, "remote", "set-url", "origin", "git@github.com:o/second.git")
    world.repositories.repos.clear()
    world.track(replacement)
    [second] = (await metrics.flow()).merged

    assert first.url == "https://github.com/o/first/pull/7"
    assert second.url == "https://github.com/o/second/pull/7"


@pytest.mark.parametrize(
    ("origin", "message", "url"),
    [
        (
            "git@gitlab.com:team/sub/repo.git",
            "Merge branch 'ticket/cf-1' into 'main'\n\nSee merge request team/sub/repo!7",
            "https://gitlab.com/team/sub/repo/-/merge_requests/7",
        ),
        (
            "git@ssh.dev.azure.com:v3/org/project/repo",
            "Merged PR 7: Ship feature",
            "https://dev.azure.com/org/project/_git/repo/pullrequest/7",
        ),
    ],
)
async def test_flow_links_to_the_review_on_the_tracked_provider(
    metrics: MetricsService, root: Path, origin: str, message: str, url: str
) -> None:
    pull_request(root, 7, "ticket/cf-1", NOW - HOUR)
    with patch.dict(ENV, at_time(NOW - HOUR + 60)):
        git(root, "commit", "--amend", "-m", message)
    git(root, "remote", "set-url", "origin", origin)
    await metrics.refresh()
    [row] = (await metrics.flow()).merged
    assert row.url == url

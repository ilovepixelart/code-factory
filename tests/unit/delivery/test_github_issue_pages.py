"""Edge responses from the bounded GitHub CLI issue reader."""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from code_factory.delivery.adapters.gh import GhResult, GhRunner
from code_factory.delivery.adapters.github_issues import issue_page
from code_factory.platform.errors import UnavailableError
from delivery_fakes import github_issues_page


def response(value: object, *, ok: bool = True, truncated: bool = False) -> GhResult:
    return GhResult(ok=ok, stdout=json.dumps(value), stderr="", truncated=truncated)


async def test_a_large_page_is_retried_from_the_same_cursor_with_fewer_issues() -> None:
    gh = AsyncMock(spec=GhRunner)
    gh.run.side_effect = [
        response(None, ok=False, truncated=True),
        response(github_issues_page([], cursor="following")),
    ]
    page = await issue_page(gh, Path(), "previous", "bug")
    assert page.following == "following"
    first, second = [call.args[1] for call in gh.run.await_args_list]
    assert first[:-1] == second[:-1]
    assert "cursor=previous" in first
    assert [first[-1], second[-1]] == ["size=100", "size=50"]


async def test_only_an_explicitly_rejected_cursor_restarts_the_sweep() -> None:
    gh = AsyncMock(spec=GhRunner)
    gh.run.return_value = response({"errors": [{"type": "INVALID_CURSOR_ARGUMENTS"}]}, ok=False)
    page = await issue_page(gh, Path(), "expired", "")
    assert page.following == ""
    assert page.issues == []


@pytest.mark.parametrize(
    "answer",
    [
        GhResult(ok=False, stdout="CLI error", stderr=""),
        response({"data": {"repository": None}}),
        response({"errors": [{"type": "RATE_LIMITED"}]}),
        response(github_issues_page([], cursor="same")),
        response(
            {
                "data": {
                    "repository": {
                        "issues": {
                            "nodes": [],
                            "pageInfo": {
                                "hasNextPage": True,
                                "endCursor": None,
                            },
                        }
                    }
                }
            }
        ),
    ],
)
async def test_incomplete_or_failed_page_is_retryable(answer: GhResult) -> None:
    gh = AsyncMock(spec=GhRunner)
    gh.run.return_value = answer
    with pytest.raises(UnavailableError):
        await issue_page(gh, Path(), "same", "")

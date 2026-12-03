import json
from typing import Any

import httpx
import pytest

from code_factory.delivery.adapters.cloud_reviews import AzureReviews, GitLabReviews
from code_factory.platform.text.git_host import GitHost, hosted_repository

SHA = "a" * 40
GL = {
    "iid": 17,
    "source_project_id": 12,
    "target_project_id": 12,
    "source_branch": "work",
    "target_branch": "main",
    "state": "opened",
    "sha": SHA,
}
AZ = {
    "pullRequestId": 17,
    "sourceRefName": "refs/heads/work",
    "targetRefName": "refs/heads/main",
    "status": "active",
    "lastMergeSourceCommit": {"commitId": SHA},
}


@pytest.mark.parametrize(
    ("remote", "web"),
    [
        ("git@github.com:acme/tools.git", "https://github.com/acme/tools"),
        ("ssh://git@gitlab.com/acme/team/tools.git", "https://gitlab.com/acme/team/tools"),
        (
            "git@ssh.dev.azure.com:v3/acme/My%20Project/tools",
            "https://dev.azure.com/acme/My%20Project/_git/tools",
        ),
        (
            "https://acme@dev.azure.com/acme/app/_git/tools",
            "https://dev.azure.com/acme/app/_git/tools",
        ),
        (
            "https://acme.visualstudio.com/DefaultCollection/app/_git/tools",
            "https://dev.azure.com/acme/app/_git/tools",
        ),
    ],
)
def test_remote_identity_is_canonical(remote: str, web: str) -> None:
    repo = hosted_repository(remote)
    assert repo is not None
    assert repo.web == web


@pytest.mark.parametrize(
    "remote",
    [
        "https://github.com.invalid/acme/demo",
        "https://gitlab.com/a/%2e%2e/b",
        "https://dev.azure.com/org/x/_git/a%2fb",
        "../checkout",
        "https://gitlab.com:123/a/b",
    ],
)
def test_unrecognized_origin_cannot_select_cloud_credentials(remote: str) -> None:
    assert hosted_repository(remote) is None


@pytest.mark.parametrize(
    ("remote", "item"),
    [
        ("https://gitlab.com/acme/group/repo", GL),
        ("https://dev.azure.com/acme/project/_git/repo", AZ),
    ],
)
async def test_provider_review_and_status_contract(remote: str, item: dict[str, Any]) -> None:
    repo = hosted_repository(remote)
    assert repo is not None
    gitlab = repo.host == GitHost.GITLAB
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and not request.url.path.endswith("/17"):
            candidates = [
                item | {"source_project_id": 99}
                if gitlab
                else item | {"forkSource": {"name": "fork"}},
                item,
            ]
            return httpx.Response(200, json=candidates if gitlab else {"value": candidates})
        return httpx.Response(200, json=item)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = GitLabReviews(repo, client) if gitlab else AzureReviews(repo, client)
        found = await provider.find("work", "main")
        created = await provider.create("work", "main", "Title", "Body")
        assert await provider.read(17) == found == created
        assert created.url == repo.review_url(17)
        assert (created.reading.head, created.branch, created.reading.base) == (SHA, "work", "main")
        await provider.status(SHA, "failure", "code-factory/checks", "failure message")
    assert json.loads(requests[1].content)["title"] == "Title"
    assert json.loads(requests[-1].content)["state"] == "failed"
    assert SHA in requests[-1].url.path

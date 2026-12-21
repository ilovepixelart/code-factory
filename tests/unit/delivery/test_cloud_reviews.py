import json
from functools import partial
from typing import Any

import httpx
import pytest

from code_factory.delivery.adapters.cloud_reviews import AzureReviews, GitLabReviews, cloud_reviews
from code_factory.platform.errors import ConflictError, UnavailableError
from code_factory.platform.text.git_host import GitHost, hosted_repository

SHA = "a" * 40
GL = {
    "iid": 17,
    "title": "Hosted repair",
    "source_project_id": 12,
    "target_project_id": 12,
    "source_branch": "work",
    "target_branch": "main",
    "state": "opened",
    "sha": SHA,
}
AZ = {
    "pullRequestId": 17,
    "title": "Hosted repair",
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
            "git@vs-ssh.visualstudio.com:v3/acme/My%20Project/tools",
            "https://dev.azure.com/acme/My%20Project/_git/tools",
        ),
        (
            "acme@vs-ssh.visualstudio.com:v3/acme/app/tools",
            "https://dev.azure.com/acme/app/_git/tools",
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
        "git@vs-ssh.visualstudio.com.invalid:v3/acme/app/repo",
        "acme@vs-ssh.visualstudio.com:v3/other/app/repo",
        "git@vs-ssh.visualstudio.com:v3/acme/%2e%2e/repo",
        "git@vs-ssh.visualstudio.com:v2/acme/app/repo",
        "https://vs-ssh.visualstudio.com/v3/acme/app/repo",
        "ssh://git@ssh.dev.azure.com:invalid/v3/acme/app/repo",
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
@pytest.mark.parametrize("draft", [False, True])
async def test_provider_review_and_status_contract(
    remote: str, item: dict[str, Any], draft: bool
) -> None:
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
        created = await provider.create("work", "main", "Title", "Body", draft=draft)
        assert await provider.read(17) == found == created
        assert created.url == repo.review_url(17)
        assert created.reading.title == "Hosted repair"
        assert (created.reading.head, created.branch, created.reading.base) == (SHA, "work", "main")
        await provider.status(SHA, "failure", "code-factory/checks", "failure message")
    payload = json.loads(requests[1].content)
    assert payload["title"] == ("Draft: Title" if draft and gitlab else "Title")
    assert payload.get("isDraft", False) == (draft and not gitlab)
    assert json.loads(requests[-1].content)["state"] == "failed"
    assert SHA in requests[-1].url.path


@pytest.mark.parametrize("status", ["success", "failed", "canceled", "running"])
async def test_gitlab_merge_binds_the_source_sha(status: str) -> None:
    repo = hosted_repository("https://gitlab.com/acme/repo")
    assert repo is not None
    payload = GL | {"head_pipeline": {"sha": SHA, "status": status}}

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            assert json.loads(request.content) == {"sha": SHA}
            return httpx.Response(409)
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = GitLabReviews(repo, client)
        result = await adapter.read(17)
        assert (
            result.reading.ci
            == {
                "success": "passed",
                "failed": "failed",
                "canceled": "failed",
                "running": "pending",
            }[status]
        )
        with pytest.raises(ConflictError):
            await adapter.merge_review(17, SHA)
        payload["head_pipeline"] = {"sha": "b" * 40, "status": "success"}
        assert (await adapter.read(17)).reading.ci == "pending"


@pytest.mark.parametrize(
    ("remote", "token_key", "auth_header"),
    [
        ("https://gitlab.com/acme/tools", "GITLAB_TOKEN", "private-token"),
        ("https://dev.azure.com/acme/app/_git/tools", "AZURE_DEVOPS_ACCESS_TOKEN", "authorization"),
        ("https://dev.azure.com/acme/app/_git/tools", "AZURE_DEVOPS_EXT_PAT", "authorization"),
    ],
)
async def test_credentials_are_used_only_by_the_selected_host(
    remote: str, token_key: str, auth_header: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = hosted_repository(remote)
    assert repo is not None
    for key in ["AZURE_DEVOPS_ACCESS_TOKEN", "AZURE_DEVOPS_EXT_PAT", "GITLAB_TOKEN"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(token_key, "test-credential")

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers[auth_header]
        return httpx.Response(302, headers={"location": "https://unrelated.example/"})

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", partial(original, transport=httpx.MockTransport(respond))
    )
    async with cloud_reviews(repo) as provider:
        with pytest.raises(UnavailableError, match="302"):
            await provider.find("work", "main")


@pytest.mark.parametrize(("code", "raw"), [(200, {"invalid": "response"}), (503, {}), (200, [])])
async def test_cloud_list_errors_and_empty_pages(code: int, raw: object) -> None:
    repo = hosted_repository("https://gitlab.com/team/tools")
    assert repo is not None
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(code, json=raw))
    ) as client:
        provider = GitLabReviews(repo, client)
        if raw == []:
            assert await provider.find("work", "main") is None
        else:
            with pytest.raises(UnavailableError):
                await provider.find("work", "main")
    assert repo.review_number(repo.review_url(17)) == 17
    assert repo.review_number("https://gitlab.com/other/tools/-/merge_requests/17") is None
    assert repo.review_number(repo.review_url(17) + "?query=bad") is None


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        ([], "no required policies"),
        ([("approved", True), ("rejected", False)], "required policies satisfied"),
        ([("queued", True)], "required policies pending"),
        ([("broken", True)], "required policy failed"),
        ([("running", None)], "policies unknown"),
    ],
)
async def test_azure_policies_use_project_identity_and_required_evaluations(
    entries: list[tuple[str, bool | None]], expected: str
) -> None:
    repo = hosted_repository("https://dev.azure.com/org/project/_git/repo")
    assert repo is not None

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/17"):
            return httpx.Response(200, json=AZ | {"repository": {"project": {"id": "project-id"}}})
        assert request.url.path == "/org/project/_apis/policy/evaluations"
        assert request.url.params["artifactId"] == "vstfs:///CodeReview/CodeReviewId/project-id/17"
        return httpx.Response(
            200,
            json={
                "value": [
                    {"configuration": {"isBlocking": blocking}, "status": status}
                    for status, blocking in entries
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        review = await AzureReviews(repo, client).read(17)
        assert review.reading.merge_state == expected


@pytest.mark.parametrize("gitlab", [False, True])
async def test_open_review_discovery_pages_past_forks(gitlab: bool) -> None:
    repo = hosted_repository(
        "https://gitlab.com/team/repo" if gitlab else "https://dev.azure.com/org/proj/_git/repo"
    )
    assert repo is not None
    pages = []

    def respond(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        pages.append(params["page"] if gitlab else params["$skip"])
        if not gitlab:
            assert params["searchCriteria.sourceRefName"] == "refs/heads/work"
            assert params["searchCriteria.targetRefName"] == "refs/heads/main"
        if len(pages) == 1:
            rows = [
                GL | {"source_project_id": 99} if gitlab else AZ | {"forkSource": {"name": "fork"}}
            ] * 100
        else:
            rows = [GL if gitlab else AZ]
        return httpx.Response(200, json=rows if gitlab else {"value": rows})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = GitLabReviews(repo, client) if gitlab else AzureReviews(repo, client)
        found = await adapter.find("work", "main")
        assert found is not None
        assert found.number == 17
    assert pages == (["1", "2"] if gitlab else ["0", "100"])


@pytest.mark.parametrize("operation", ["gitlab-read", "gitlab-merge", "azure-read"])
async def test_response_for_another_review_cannot_confirm_the_requested_one(operation: str) -> None:
    azure = operation == "azure-read"
    repo = hosted_repository(
        "https://dev.azure.com/o/p/_git/r" if azure else "https://gitlab.com/o/r"
    )
    assert repo is not None
    payload = AZ | {"pullRequestId": 18} if azure else GL | {"iid": 18, "state": "merged"}
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as client:
        if azure:
            response = AzureReviews(repo, client).read(17)
        elif operation == "gitlab-merge":
            response = GitLabReviews(repo, client).merge_review(17, SHA)
        else:
            response = GitLabReviews(repo, client).read(17)
        with pytest.raises(UnavailableError, match="different review"):
            await response


@pytest.mark.parametrize(
    ("remote", "payload"),
    [
        ("https://gitlab.com/o/r", GL | {"source_project_id": 99}),
        ("https://dev.azure.com/o/p/_git/r", AZ | {"forkSource": {}}),
    ],
)
async def test_direct_review_lookup_refuses_a_fork_with_the_same_branch_and_sha(
    remote: str, payload: dict[str, Any]
) -> None:
    repo = hosted_repository(remote)
    assert repo is not None
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as client:
        provider = (
            GitLabReviews(repo, client)
            if repo.host == GitHost.GITLAB
            else AzureReviews(repo, client)
        )
        with pytest.raises(UnavailableError, match="fork"):
            await provider.read(17)

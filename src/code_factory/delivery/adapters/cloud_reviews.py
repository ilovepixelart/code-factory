"""Cloud review requests for GitLab.com and Azure Repos, scoped to the tracked Git origin."""

import os
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from http import HTTPStatus
from typing import Protocol, override
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field, ValidationError

from code_factory.delivery.models import Ci, PullReading, PullState
from code_factory.platform.errors import ConflictError, UnavailableError
from code_factory.platform.text.git_host import GitHost, HostedRepository

PAGE_SIZE = 100
_GITLAB_STATES: dict[str, PullState] = {"opened": "open", "merged": "merged", "closed": "closed"}
_AZURE_STATES: dict[str, PullState] = {
    "active": "open",
    "completed": "merged",
    "abandoned": "closed",
}


@dataclass(frozen=True)
class HostedReview:
    """A cloud review and the source branch currently under review."""

    number: int
    url: str
    branch: str
    reading: PullReading


class ReviewProvider(Protocol):
    """Operations needed to adopt, open and refresh a hosted review."""

    async def status(self, commit: str, state: str, context: str, description: str) -> None:
        """Report a named check on one source commit."""
        ...

    def opened(self, branch: str = "", base: str = "") -> AsyncGenerator[HostedReview]:
        """Iterate open reviews originating in this repository."""
        ...

    async def find(self, branch: str, base: str) -> HostedReview | None:
        """Find an open review for these source and target branches."""
        ...

    async def create(self, branch: str, base: str, title: str, body: str) -> HostedReview:
        """Open a review for a branch already pushed to the host."""
        ...

    async def read(self, number: int) -> HostedReview:
        """Read a review by its repository-local number."""
        ...


class _Pipeline(BaseModel):
    sha: str
    status: str

    def outcome(self, head: str) -> Ci:
        """Only attribute a pipeline result to its tested source revision."""
        if self.sha != head:
            return "pending"
        if self.status == "success":
            return "passed"
        if self.status in {"failed", "canceled"}:
            return "failed"
        return "pending"


class _MergeRequest(BaseModel):
    title: str = ""
    iid: int = Field(gt=0)
    source_branch: str
    target_branch: str
    state: str
    sha: str
    draft: bool = False
    has_conflicts: bool = False
    detailed_merge_status: str = ""
    head_pipeline: _Pipeline | None = None
    source_project_id: int
    target_project_id: int


class _Commit(BaseModel):
    commit_id: str = Field("", alias="commitId")


class _PullRequest(BaseModel):
    title: str = ""
    pull_request_id: int = Field(gt=0, alias="pullRequestId")
    source_ref_name: str = Field(alias="sourceRefName")
    target_ref_name: str = Field(alias="targetRefName")
    status: str
    last_merge_source_commit: _Commit | None = Field(None, alias="lastMergeSourceCommit")
    is_draft: bool = Field(False, alias="isDraft")
    merge_status: str = Field("", alias="mergeStatus")


class _Cloud(ReviewProvider):
    def __init__(self, repo: HostedRepository, client: httpx.AsyncClient) -> None:
        self.repo = repo
        self.client = client

    @override
    async def find(self, branch: str, base: str) -> HostedReview | None:
        """Check the returned branches even when the host applies query filters."""
        async with aclosing(self.opened(branch, base)) as listing:
            async for review in listing:
                if review.branch == branch and review.reading.base == base:
                    return review
        return None

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: dict[str, object] | None = None,
    ) -> object:
        try:
            response = await self.client.request(method, path, params=params, json=body)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            msg = f"{self.repo.host} returned HTTP {error.response.status_code} for {method}"
            if error.response.status_code == HTTPStatus.CONFLICT:
                raise ConflictError(msg) from None
            raise UnavailableError(msg) from None
        except httpx.RequestError, ValueError:
            raise UnavailableError(f"{self.repo.host} did not return a usable response") from None


class GitLabReviews(_Cloud):
    """Merge requests identified by project path and project-local IID."""

    @property
    def path(self) -> str:
        """The API endpoint for reviews in this repository."""
        project = quote("/".join(self.repo.parts), safe="")
        return f"https://gitlab.com/api/v4/projects/{project}/merge_requests"

    def _review(self, raw: object) -> HostedReview:
        item = _MergeRequest.model_validate(raw)
        if item.source_project_id != item.target_project_id:
            raise UnavailableError("GitLab review originates in a fork")
        return HostedReview(
            item.iid,
            self.repo.review_url(item.iid),
            item.source_branch,
            PullReading(
                title=item.title,
                head=item.sha,
                base=item.target_branch,
                draft=item.draft,
                conflict=item.has_conflicts,
                state=_GITLAB_STATES.get(item.state, ""),
                merge_state=item.detailed_merge_status,
                ci=item.head_pipeline.outcome(item.sha) if item.head_pipeline else "pending",
            ),
        )

    def _requested_review(self, raw: object, number: int) -> HostedReview:
        review = self._review(raw)
        if review.number != number:
            raise UnavailableError("GitLab returned a different review")
        return review

    async def merge_review(self, number: int, expected_head: str) -> HostedReview:
        """Ask GitLab to merge immediately only if the reviewed source commit still matches."""
        raw = await self.request("PUT", f"{self.path}/{number}/merge", body={"sha": expected_head})
        return self._requested_review(raw, number)

    @override
    async def status(self, commit: str, state: str, context: str, description: str) -> None:
        """Report a named check on one source commit."""
        path = self.path.removesuffix("/merge_requests")
        await self.request(
            "POST",
            f"{path}/statuses/{commit}",
            body={
                "state": {"failure": "failed", "error": "failed"}.get(state, state),
                "name": context,
                "description": description,
            },
        )

    @override
    async def opened(self, branch: str = "", base: str = "") -> AsyncGenerator[HostedReview]:
        """Iterate open reviews originating in this repository."""
        filters = {"state": "opened", "per_page": str(PAGE_SIZE)}
        if branch:
            filters["source_branch"] = branch
        if base:
            filters["target_branch"] = base
        page = 1
        while True:
            raw = await self.request("GET", self.path, params=filters | {"page": str(page)})
            if not isinstance(raw, list):
                raise UnavailableError("GitLab returned an invalid merge request list")
            for record in raw:
                item = _MergeRequest.model_validate(record)
                if item.source_project_id == item.target_project_id:
                    yield self._review(record)
            if len(raw) < PAGE_SIZE:
                return
            page += 1

    @override
    async def create(self, branch: str, base: str, title: str, body: str) -> HostedReview:
        """Open a review for a branch already pushed to the host."""
        raw = await self.request(
            "POST",
            self.path,
            body={
                "source_branch": branch,
                "target_branch": base,
                "title": title,
                "description": body,
            },
        )
        return self._review(raw)

    @override
    async def read(self, number: int) -> HostedReview:
        """Read a review by its repository-local number."""
        return self._requested_review(await self.request("GET", f"{self.path}/{number}"), number)


class AzureReviews(_Cloud):
    """Azure Repos pull requests using API version 7.1."""

    @property
    def path(self) -> str:
        """The API endpoint for reviews in this repository."""
        org, project, repo = (quote(part, safe="") for part in self.repo.parts)
        return f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo}/pullrequests"

    def _review(self, raw: object) -> HostedReview:
        if isinstance(raw, dict) and raw.get("forkSource") is not None:
            raise UnavailableError("Azure Repos review originates in a fork")
        item = _PullRequest.model_validate(raw)
        return HostedReview(
            item.pull_request_id,
            self.repo.review_url(item.pull_request_id),
            item.source_ref_name.removeprefix("refs/heads/"),
            PullReading(
                title=item.title,
                head=item.last_merge_source_commit.commit_id
                if item.last_merge_source_commit
                else "",
                base=item.target_ref_name.removeprefix("refs/heads/"),
                draft=item.is_draft,
                state=_AZURE_STATES.get(item.status, ""),
                merge_state=item.merge_status,
                conflict=item.merge_status == "conflicts",
                ci="pending",
            ),
        )

    @override
    async def status(self, commit: str, state: str, context: str, description: str) -> None:
        """Report a named check on one source commit."""
        path = self.path.removesuffix("/pullrequests")
        await self.request(
            "POST",
            f"{path}/commits/{commit}/statuses",
            params={"api-version": "7.1"},
            body={
                "state": {"success": "succeeded", "failure": "failed"}.get(state, state),
                "context": {"name": context, "genre": "code-factory"},
                "description": description,
            },
        )

    @override
    async def opened(self, branch: str = "", base: str = "") -> AsyncGenerator[HostedReview]:
        """Iterate open reviews originating in this repository."""
        filters = {"api-version": "7.1", "searchCriteria.status": "active", "$top": str(PAGE_SIZE)}
        if branch:
            filters["searchCriteria.sourceRefName"] = f"refs/heads/{branch}"
        if base:
            filters["searchCriteria.targetRefName"] = f"refs/heads/{base}"
        skip = 0
        while True:
            raw = await self.request("GET", self.path, params=filters | {"$skip": str(skip)})
            if not isinstance(raw, dict) or not isinstance(items := raw.get("value"), list):
                raise UnavailableError("Azure Repos returned an invalid pull request list")
            for item in items:
                if isinstance(item, dict) and item.get("forkSource") is None:
                    yield self._review(item)
            if len(items) < PAGE_SIZE:
                return
            skip += len(items)

    @override
    async def create(self, branch: str, base: str, title: str, body: str) -> HostedReview:
        """Open a review for a branch already pushed to the host."""
        raw = await self.request(
            "POST",
            self.path,
            params={"api-version": "7.1"},
            body={
                "sourceRefName": f"refs/heads/{branch}",
                "targetRefName": f"refs/heads/{base}",
                "title": title,
                "description": body,
            },
        )
        return self._review(raw)

    @override
    async def read(self, number: int) -> HostedReview:
        """Read the request and the policies applied to this Azure project and PR."""
        raw = await self.request("GET", f"{self.path}/{number}", params={"api-version": "7.1"})
        review = self._review(raw)
        if review.number != number:
            raise UnavailableError("Azure Repos returned a different review")
        project_id = _project_id(raw)
        if not project_id or review.reading.state != "open":
            return review
        endpoint = self.path.split("/_apis/git/", 1)[0] + "/_apis/policy/evaluations"
        policies = await self.request(
            "GET",
            endpoint,
            params={
                "api-version": "7.1-preview.1",
                "artifactId": f"vstfs:///CodeReview/CodeReviewId/{project_id}/{number}",
                "$top": str(PAGE_SIZE),
            },
        )
        state = _policy_state(policies)
        return HostedReview(
            review.number,
            review.url,
            review.branch,
            review.reading.model_copy(update={"merge_state": state}),
        )


def _project_id(raw: object) -> str:
    repo = raw.get("repository") if isinstance(raw, dict) else None
    project = repo.get("project") if isinstance(repo, dict) else None
    value = project.get("id") if isinstance(project, dict) else None
    return value if isinstance(value, str) else ""


def _policy_state(raw: object) -> str:
    entries = raw.get("value") if isinstance(raw, dict) else None
    if not isinstance(entries, list) or len(entries) >= PAGE_SIZE:
        return "policies unknown"
    outcomes = set()
    for entry in entries:
        config = entry.get("configuration") if isinstance(entry, dict) else None
        if not isinstance(config, dict) or not isinstance(config.get("isBlocking"), bool):
            return "policies unknown"
        if config["isBlocking"] and config.get("isEnabled", True):
            outcomes.add(str(entry.get("status")))
    if outcomes & {"rejected", "broken"}:
        return "required policy failed"
    if outcomes - {"approved", "notApplicable"}:
        return "required policies pending"
    return "required policies satisfied" if outcomes else "no required policies"


@asynccontextmanager
async def cloud_reviews(repo: HostedRepository) -> AsyncGenerator[ReviewProvider]:
    """Bind credentials exclusively to one recognized public-cloud provider."""
    headers: dict[str, str] = {}
    auth = None
    if repo.host == GitHost.GITLAB:
        if token := os.environ.get("GITLAB_TOKEN", ""):
            headers["PRIVATE-TOKEN"] = token
        adapter = GitLabReviews
    elif repo.host == GitHost.AZURE:
        if bearer := os.environ.get("AZURE_DEVOPS_ACCESS_TOKEN", ""):
            headers["Authorization"] = f"Bearer {bearer}"
        elif pat := os.environ.get("AZURE_DEVOPS_EXT_PAT", ""):
            auth = httpx.BasicAuth("", pat)
        adapter = AzureReviews
    else:
        raise ValueError("Expected a GitLab or Azure Repos repository")
    async with httpx.AsyncClient(
        headers=headers, auth=auth, timeout=20, follow_redirects=False
    ) as client:
        try:
            yield adapter(repo, client)
        except ValidationError:
            raise UnavailableError(f"{repo.host} returned an invalid review") from None

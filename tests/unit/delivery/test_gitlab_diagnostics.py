"""A repair gets evidence only from the failed pipeline on its own review and head."""

import httpx
import pytest

from code_factory.delivery.adapters.cloud_reviews import GitLabReviews
from code_factory.delivery.adapters.gitlab_diagnostics import gitlab_failure
from code_factory.platform.text.git_host import hosted_repository

HEAD = "a" * 40
PIPELINE = {"id": 9, "project_id": 1, "sha": HEAD, "status": "failed"}
REVIEW = {
    "iid": 17,
    "state": "opened",
    "sha": HEAD,
    "source_project_id": 1,
    "target_project_id": 1,
    "head_pipeline": PIPELINE,
}


@pytest.mark.parametrize(
    ("review", "jobs", "expected_reads"),
    [
        (REVIEW | {"source_project_id": 2}, [], 1),
        (REVIEW | {"head_pipeline": PIPELINE | {"sha": "b" * 40}}, [], 1),
        (REVIEW | {"head_pipeline": PIPELINE | {"status": "success"}}, [], 1),
        (REVIEW, {"error": "missing jobs"}, 2),
        (
            REVIEW,
            [
                {
                    "name": "unit",
                    "status": "failed",
                    "allow_failure": False,
                    "pipeline": {"id": 10, "sha": HEAD},
                }
            ],
            2,
        ),
    ],
)
async def test_unverified_pipeline_or_jobs_supply_no_evidence(
    review: dict[str, object], jobs: object, expected_reads: int
) -> None:
    repo = hosted_repository("https://gitlab.com/team/project")
    assert repo is not None
    reads = []

    def respond(request: httpx.Request) -> httpx.Response:
        reads.append(request.url.path)
        return httpx.Response(200, json=jobs if request.url.path.endswith("/jobs") else review)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await gitlab_failure(GitLabReviews(repo, client), 17, HEAD) is None
    assert len(reads) == expected_reads

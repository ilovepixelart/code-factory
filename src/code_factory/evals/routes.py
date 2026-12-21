"""The Agents page's Scorers table: each scorer's answers over 7 and 30 days."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from code_factory.evals.models import BenchmarkPage, Counts, EvalRecord
from code_factory.evals.models.improvements import LinkedFailure
from code_factory.evals.rules import pass_rate
from code_factory.evals.service import EvalService, JudgeService
from code_factory.evals.service.improvements import LinkedImprovements
from code_factory.factory.models import ImprovementPage
from code_factory.platform.web.dependencies import service_of

router = APIRouter(prefix="/api", tags=["evals"])

JudgeDep = Annotated[JudgeService, Depends(service_of(JudgeService))]


def _window(counts: Counts) -> dict[str, Any]:
    return {**counts.model_dump(), "pass_rate": pass_rate(counts)}


@router.get("/scorers", summary="Each repository's scorers and their answers")
async def scorers(judge: JudgeDep) -> dict[str, list[dict[str, Any]]]:
    """One row per `[[scorers]]` entry, in file order; `ticket` is its open filed ticket."""
    rows = await judge.scorer_table()
    return {
        "scorers": [
            {
                "repository": row.repository, "name": row.name, "question": row.question,
                "stage": row.stage, "sample": row.sample, "threshold": row.threshold,
                "week": _window(row.week), "month": _window(row.month), "ticket": row.ticket,
            }
            for row in rows
        ]
    }  # fmt: skip


@router.get("/evals/benchmarks", summary="Completed benchmark receipts in the selected UTC range")
async def benchmarks(
    service: Annotated[EvalService, Depends(service_of(EvalService))],
    since: Annotated[AwareDatetime, Query(alias="from")],
    to: AwareDatetime,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
) -> BenchmarkPage:
    """Read newest first. Pass the returned cursor to continue within the same range."""
    return await service.benchmarks(since, to, limit, cursor)


@router.get(
    "/evals/benchmarks/{record_id}", summary="Read a completed benchmark with task evidence"
)
async def benchmark(
    record_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
    service: Annotated[EvalService, Depends(service_of(EvalService))],
) -> EvalRecord:
    """Load task outcomes on demand when comparing receipts."""
    return await service.benchmark(record_id)


class ImprovementLink(BaseModel):
    """The evidence and pull identified by the operator."""

    model_config = ConfigDict(extra="forbid")

    repository: str = Field(min_length=1)
    failure_id: int = Field(gt=0, le=2**63 - 1)
    pull_url: str = Field(min_length=1)


@router.put(
    "/evals/improvement-links",
    status_code=204,
    summary="Link a scorer failure to its improvement PR",
)
async def link_improvement(
    entry: ImprovementLink,
    service: Annotated[LinkedImprovements, Depends(service_of(LinkedImprovements))],
) -> None:
    """Record the operator's association. Repeating the same request is idempotent."""
    await service.link(entry.repository, entry.failure_id, entry.pull_url)


@router.get("/evals/improvement-failures", summary="Read the newest 50 linked negative answers")
async def improvement_failures(
    service: Annotated[LinkedImprovements, Depends(service_of(LinkedImprovements))],
    pull_url: Annotated[str, Query(min_length=1, max_length=4096)],
) -> list[LinkedFailure]:
    """Exact lookup of an existing association. No outbound request to the URL."""
    return await service.failures(pull_url)


@router.get("/evals/improvements", summary="Page through linked self-improvement PRs")
async def improvement_page(
    service: Annotated[LinkedImprovements, Depends(service_of(LinkedImprovements))],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
) -> ImprovementPage:
    """Continue after the PR identity returned with the previous page."""
    return await service.page(limit, cursor)

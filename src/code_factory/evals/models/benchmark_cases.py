"""Test case counts supplied by a benchmark runner."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

CaseCount = Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)]


class BenchmarkCases(BaseModel):
    """Runner-reported case executions across all attempts, partitioned by outcome."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    passed: CaseCount
    failed: CaseCount
    skipped: CaseCount
    cancelled: CaseCount

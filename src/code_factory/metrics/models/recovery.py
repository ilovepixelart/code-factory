"""Retry observations and aggregated recovery metrics."""

from typing import Literal

from code_factory.metrics.models.base import Dto

type Cohort = Literal["same", "switched", "remote"]


class RetryTrace(Dto):
    """A bounded, log-free timeline for one linked attempt."""

    ticket: str
    repository: str
    stage: str
    previous_run: str
    run: str
    started: float
    gap_seconds: float
    duration_seconds: float | None
    exit_code: int | None
    finding: str


class RecoveryFact(Dto):
    """One retry with a validated predecessor and attributable evidence."""

    trace: RetryTrace | None = None
    cohort: Cohort
    stage: str
    recovered: bool | None
    duration_seconds: float | None = None
    unsuccessful_run: bool = False
    owner_input: bool
    tokens: int | None
    cost: float | None
    estimated: bool


class RecoveryCounts(Dto):
    """Counts of attempts. Pending attempts are excluded from the outcome denominator."""

    attempts: int
    pending: int
    recovered: int
    unsuccessful_runs: int
    missing_evidence: int
    median_gap_seconds: float | None
    timed: int
    median_seconds: float | None
    p95_seconds: float | None
    owner_input: int
    recovered_without_input: int
    tokens: int
    tokens_missing: int
    cost: float
    cost_missing: int
    estimated: bool


class RecoveryReport(Dto):
    """Retries in a rolling window by stage and by the location and identity of the agent."""

    total: RecoveryCounts
    by_agent: dict[str, RecoveryCounts]
    by_stage: dict[str, RecoveryCounts]
    recent_failures: list[RetryTrace]

"""Owner observations about a particular merged change."""

from pydantic import BaseModel, ConfigDict, Field


class Observation(BaseModel):
    """Null means unassessed. Zero is an explicit observation."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    pull_url: str = Field(min_length=1, max_length=2048)
    interventions: int | None = Field(ge=0, le=1_000_000)
    escaped_defects: int | None = Field(ge=0, le=1_000_000)


class MergeOutcome(Observation):
    """Latest observations for a pull, with its merge time and canonical ticket."""

    ticket: str
    repository: str
    title: str
    merged_at: float
    owner_minutes: int | None
    run_usd: float | None
    estimated: bool
    fixes: int | None

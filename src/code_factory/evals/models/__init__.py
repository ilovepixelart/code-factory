"""What the evals module takes and answers: enums and values, no IO."""

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from code_factory.evals.models.benchmark_cases import BenchmarkCases

_INT_MAX = 2**31 - 1
_BIGINT_MAX = 2**63 - 1


class Frozen(BaseModel):
    """Values are compared and shared, never edited."""

    model_config = ConfigDict(frozen=True)


class LinkedFailure(Frozen):
    """An operator-linked negative scorer answer, without the session payload."""

    repository: str
    scorer: str
    session_id: str
    at: AwareDatetime
    evidence: str


class Kind(StrEnum):
    """What a suite run measures."""

    BUILD = "build"
    REVIEW = "review"


class Stage(StrEnum):
    """The stage whose agent a task set measures."""

    SPEC = "spec"
    BUILD = "build"
    REVIEW = "review"


class Role(StrEnum):
    """What a task run is: a build task, a review of an escape, a review of a clean change."""

    BUILD = "build"
    ESCAPE = "escape"
    CLEAN = "clean"


class Answer(StrEnum):
    """What a scorer's agent answers."""

    YES = "yes"
    NO = "no"
    UNCLEAR = "unclear"


class StartedBy(StrEnum):
    """Who asked for a judging: the owner on the command line, or the daily pass."""

    OWNER = "owner"
    SCHEDULE = "schedule"


class JudgementKind(StrEnum):
    """The two row shapes of `eval_judgements`."""

    SCORE = "score"
    ANSWER = "answer"


class BuildTask(Frozen):
    """A `[[task]]` of a build set: a prompt, a base commit and the command that proves it."""

    id: str
    base: str
    prompt: str
    check: str


class ReviewTask(Frozen):
    """A `[[review]]` entry: a change to review. `files` is None for a clean change."""

    id: str
    ticket: str
    base: str
    head: str
    files: tuple[str, ...] | None = None
    defect: str = ""


class TaskSet(Frozen):
    """A parsed `.code-factory/evals/<set>.toml`."""

    stage: Stage
    tasks: tuple[BuildTask, ...] = ()
    reviews: tuple[ReviewTask, ...] = ()


class Merge(Frozen):
    """A first-parent merge into the default branch: its commit and its two parents."""

    sha: str
    base: str
    head: str
    branch: str


class TicketFacts(Frozen):
    """What the eval rules read of a ticket."""

    id: str
    title: str = ""
    description: str = ""
    branch: str = ""
    caused_by: tuple[str, ...] = ()


class Setup(Frozen):
    """What a record measured; an empty field equals an absent one."""

    stage: str = "build"
    runtime: str = ""
    model: str = ""
    instructions: str = ""
    memory: bool = False
    lesson: str = ""
    agent: str = ""
    connection: str = ""


class TaskRun(Frozen):
    """One run of one task: `passed` for a build or escape run, `blocking` for a clean run."""

    task_id: str
    run_no: int = Field(ge=-(2**31), le=_INT_MAX)
    role: Role
    passed: bool | None = None
    blocking: int | None = Field(default=None, ge=0, le=_INT_MAX)

    @model_validator(mode="after")
    def role_fields(self) -> Self:
        """Match the result fields recorded for each task role."""
        if self.role is Role.CLEAN:
            if self.passed is not None:
                msg = "a clean task must omit passed"
                raise ValueError(msg)
        elif self.passed is None or self.blocking is not None:
            msg = "a build or escape task requires passed and must omit blocking"
            raise ValueError(msg)
        return self


class BenchmarkMetadata(Frozen):
    """Runner attestation for a completed run of an immutable task and scoring manifest."""

    model_config = ConfigDict(extra="forbid")

    revision: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    runner: str = Field(min_length=1, max_length=256, pattern=r"^\S+$")
    status: Literal["completed"]
    cases: BenchmarkCases | None = None
    k: int | None = Field(default=None, gt=0, le=_INT_MAX)


class EvalSummary(Frozen):
    """Measurements and setup of one recorded suite run."""

    model_config = ConfigDict(extra="forbid")

    id: int = 0
    repository: str
    set_name: str
    kind: Kind
    recorded_at: AwareDatetime
    setup: Setup
    runs: int = Field(gt=0, le=_INT_MAX)
    pass_at_1: float | None = Field(default=None, ge=0, le=1)
    pass_k: float | None = Field(default=None, ge=0, le=1)
    pass_at_k: float | None = Field(default=None, ge=0, le=1)
    caught: float | None = Field(default=None, ge=0, le=1)
    false_findings: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    failed: int | None = Field(default=None, ge=0, le=_INT_MAX)
    cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    tokens: int | None = Field(default=None, ge=0, le=_BIGINT_MAX)
    benchmark: BenchmarkMetadata | None = None
    receipt: str | None = Field(default=None, max_length=256, pattern=r"^[A-Za-z0-9_.:/-]+$")


class BenchmarkPage(Frozen):
    """Completed benchmarks in descending completion order."""

    items: list[EvalSummary]
    next_cursor: int | None


class EvalRecord(EvalSummary):
    """The suite receipt and its optional task-level evidence."""

    task_runs: tuple[TaskRun, ...] = ()

    @model_validator(mode="after")
    def score_fields(self) -> Self:
        """An imported suite provides the metrics of its own kind and a valid setup."""
        if self.benchmark is not None:
            if self.receipt is None:
                msg = "a benchmark requires a source receipt"
                raise ValueError(msg)
            if (self.kind is Kind.BUILD) != (self.benchmark.k is not None):
                msg = "build benchmarks require k and review benchmarks must omit it"
                raise ValueError(msg)
        if self.receipt is None:
            return self
        seen: set[tuple[str, int]] = set()
        for task in self.task_runs:
            key = (task.task_id, task.run_no)
            if key in seen:
                msg = f"duplicate task run {task.task_id!r}, run {task.run_no}"
                raise ValueError(msg)
            seen.add(key)
        build = (self.pass_at_1, self.pass_k, self.pass_at_k)
        review = (self.caught, self.false_findings, self.failed)
        present, absent = (build, review) if self.kind is Kind.BUILD else (review, build)
        if any(field is None for field in present) or any(field is not None for field in absent):
            msg = f"{self.kind.value} suite results must supply all metrics of that kind only"
            raise ValueError(msg)
        if self.setup.stage not in Stage:
            msg = "the setup stage must be spec, build or review"
            raise ValueError(msg)
        if not any((self.setup.runtime, self.setup.model, self.setup.agent)):
            msg = "the receipt must identify the setup by its runtime, model or agent"
            raise ValueError(msg)
        return self


class Comparison(Frozen):
    """The lines of a comparison and whether the candidate loses (or has nothing to compare)."""

    lines: tuple[str, ...]
    loses: bool


class EscapeReport(Frozen):
    """What `add_escapes` added and each bug it skipped with the reason."""

    added: int = 0
    skipped: tuple[tuple[str, str], ...] = ()


class Finding(Frozen):
    """One finding of a review run."""

    severity: str
    path: str = ""
    line: int = 0
    text: str = ""


class ReviewOutcome(Frozen):
    """What one review run scored."""

    caught: bool
    blocking: int


class LessonVerdict(Frozen):
    """What `judge_lesson` decided."""

    lines: tuple[str, ...]
    loaded: bool


class Scorer(Frozen):
    """A yes or no question asked of sessions, from `[[scorers]]`."""

    name: str
    question: str
    stage: str = ""
    sample: float = 1.0
    threshold: int = 10


class AnswerRow(Frozen):
    """A recorded scorer answer."""

    session_id: str
    scorer: str
    answer: Answer
    evidence: str
    at: datetime


class Filed(Frozen):
    """A ticket a scorer filed: its source (`scorer:<name>@<epoch>`), whether it is open."""

    source: str
    open: bool
    id: str


class Counts(Frozen):
    """Answers in a window."""

    yes: int = 0
    no: int = 0
    unclear: int = 0


class ScorerFiring(Frozen):
    """A ticket a scorer is due to file; the follower files it."""

    scorer: str
    title: str
    body: str
    source: str
    kind: str = "bug"
    label: str = "scorer"


class ScorerRow(Frozen):
    """One line of the Agents page's Scorers table."""

    repository: str
    name: str
    question: str
    stage: str
    sample: float
    threshold: int
    week: Counts
    month: Counts
    ticket: str


class Judged(Frozen):
    """A judged session."""

    session: str
    score: int
    findings: tuple[str, ...]


class Asked(Frozen):
    """A scorer's answer about a session."""

    session: str
    scorer: str
    answer: Answer


class JudgingResult(Frozen):
    """The lines a judging printed, whether any session failed, whether the budget stopped it."""

    lines: tuple[str, ...] = ()
    failed: int = 0
    stopped: bool = False


class SessionEnd(Frozen):
    """A session and its last event."""

    session_id: str
    last_event_at: float


class RecurringFailure(Frozen):
    """A check step that failed the same way in several sessions."""

    step: str
    code: int
    sessions: tuple[str, ...]
    statement: str


class MemoryDraft(Frozen):
    """A memory entry the module proposes."""

    kind: str
    statement: str
    source: str
    why: str


class MemoryProposal(Frozen):
    """The memory module's merge or retire proposal."""

    action: str
    name: str
    into: str = ""
    guard: str = ""


class MemoryPair(Frozen):
    """Two entries that may contradict or share a subject."""

    kind: str
    one: str
    other: str
    topics: tuple[str, ...] = ()


class Consolidation(Frozen):
    """What memory proposes to merge, retire and decide."""

    proposals: tuple[MemoryProposal, ...] = ()
    pairs: tuple[MemoryPair, ...] = ()

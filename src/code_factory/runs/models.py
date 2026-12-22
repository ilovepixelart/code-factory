"""DTOs of the runs module: a run, what the board shows of it, and what a start takes and gives."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# The review roles a repository may add (`[agents] review_roles`): each a run of its own before
# the review, read-only on the board.
ROLE_STAGES = ("qa", "security", "tests")
# A second reader of the Spec's documents and of a Build's plan, each opt-in.
READER_STAGES = ("read", "critique")
STAGES = ("spec", "build", "review", "split", "coordinate", *ROLE_STAGES, *READER_STAGES)
PERMISSION_MODES = ("acceptEdits", "bypassPermissions")
PERMISSION_WAIT_S = 540  # Same lifetime for the owner prompt, hook wait and reply link.
COORDINATOR = "coordinator"
STOPPED_CODE = -15  # SIGTERM as asyncio reports it
UNKNOWN_CODE = -1  # the run ended and nothing says how
SPAWN_FAILED_CODE = -258  # no process started, count toward the queue failure cap
TIMEOUT_CODE = -256  # the wrapper killed its group at the deadline
BUILD_UNVERIFIED_CODE = -257  # the board could not verify the build's output
BUILD_UNVERIFIED_REASON = "Build produced no verifiable committed changes"

RunState = Literal["running", "finished", "failed", "stopped", "limited"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class StartupEvent(_Frozen):
    """A ticket that could not start, including attempts that never got a session."""

    at: datetime
    ticket: str
    repository: str
    stage: str
    source: Literal["Manual", "Queue", "Launch", "Run"]
    reason: str
    run_id: str = ""
    agent: str = ""
    diagnostic: str = ""


class Run(_Frozen):
    """One run of an agent: every column of the `runs` table.

    `exit_code` is `None` while the run is active, negative for a signal and -1 when the outcome
    is unknown. `commits` is `None` when none were recorded, which is not the same as none made.
    """

    factory_id: str = ""
    stop_requested: str | None = None
    id: str
    ticket_id: int | None = None
    ticket_key: str
    repository: str
    branch: str = ""
    worktree: str = ""
    log: str = ""
    stage: str
    pid: int | None = None
    pid_started_at: datetime | None = None
    started_at: datetime
    awake_started_at: datetime | None = None
    looping: bool = False
    permissions: str = "bypassPermissions"
    iteration: int = 1
    attempt: int = 0
    continued: bool = False
    exit_code: int | None = None
    ended_at: datetime | None = None
    settled_at: datetime | None = None
    cost: float | None = None
    cost_estimated: bool = False
    tokens: int | None = None
    cache_read: int | None = None
    turns: int | None = None
    halted: str = ""
    instructions: str = ""
    model: str = ""
    agent: str = ""
    connection: str = ""
    head: str = ""
    judged_head: str = ""
    tests_checked: bool = False
    uncommitted: bool = False
    commits: list[str] | None = None
    limited_until: datetime | None = None
    resume_refused: str = ""
    context: str = ""
    context_at: datetime | None = None
    memory_digest: str | None = None


class RunView(_Frozen):
    """What a board card and `list_runs` show of a run."""

    id: str
    ticket_id: str
    stage: str
    agent: str
    model: str
    state: RunState
    started_at: datetime
    ended_at: datetime | None = None
    exit_code: int | None = None
    halted: str = ""
    limited_until: datetime | None = None
    tokens: int | None = None
    cost: float | None = None
    cost_estimated: bool = False
    commits: list[str] | None = None
    uncommitted: bool = False


class Repair(_Frozen):
    """A scheduler repair bound to the branch head that needs it."""

    head: str
    base_branch: str = ""
    hosted_digest: str = ""
    reason: Literal["ci", "conflict"]
    task: str


class StartOptions(_Frozen):
    """How a start differs from the plain one.

    `tree` is a ready worktree name the follower hands over; `attempt` numbers parallel attempts.
    """

    looping: bool = False
    permissions: str = "bypassPermissions"
    iteration: int = 1
    attempt: int = 0
    prompt: str | None = None
    nudge: str | None = None
    tree: str | None = None
    repair: Repair | None = None
    expected_head: str = ""
    retry_run: str = ""


class Started(_Frozen):
    """The runs a start made: one per attempt under one claim."""

    runs: list[Run]


class Ended(_Frozen):
    """A run a collection pass ended: its limit when it hit one, whether it was stopped."""

    run: Run
    limit_until: datetime | None = None
    stopped: bool = False


class PermissionRequest(_Frozen):
    """A tool call an agent waits on the owner for."""

    factory_id: str = ""
    id: str
    run_id: str | None = None
    repository: str
    ticket_key: str
    tool: str
    summary: str
    kind: str | None = None
    note: str = ""
    requested_at: datetime
    verdict: Literal["allow", "deny"] | None = None
    answered_at: datetime | None = None
    answered_by: str = ""
    status: Literal["pending", "answered", "expired", "withdrawn"] = "pending"


class PreviewStatus(_Frozen):
    """A ticket's live preview as the ticket page shows it."""

    configured: bool
    running: bool
    unavailable_reason: str | None = None
    port: int | None = None
    address: str | None = None
    started: datetime | None = None
    idle_seconds: int | None = None


class DayUsage(_Frozen):
    """One UTC day's usage by one agent on one model."""

    day: str
    agent: str
    model: str
    runs: int = 0
    tokens: int = 0
    cost: float = 0.0


class TicketLimits(_Frozen):
    """Opt-in limits for one ticket across agents, installations and stages."""

    tokens: int | None = None
    seconds: int | None = None
    retries: int | None = None
    attempts: int | None = None

    @property
    def enabled(self) -> bool:
        """A zero retry limit is an explicit ban on repeat attempts."""
        return any(value is not None for value in (self.tokens, self.seconds, self.retries))


class BudgetScope(_Frozen):
    """A budget a start is checked against: its name, the limit and what is spent."""

    name: Literal["ticket", "month"]
    budget: float
    spent: float
    month: str = ""


class RunCost(_Frozen):
    """The cost facts of an ended run the budget review reads."""

    id: str
    priced: bool
    cost: float | None = None
    ended: bool = True


class Decision(_Frozen):
    """One decision on a permission request."""

    at: datetime
    repository: str
    ticket_key: str
    tool: str
    decision: Literal["allow", "deny"]
    by: Literal["policy", "reviewer", "owner"]
    reason: str = ""


class Halt(_Frozen):
    """The stop of every agent: when and by whom."""

    halted_at: datetime
    by: str


class PreviewRecord(_Frozen):
    """A running preview: its process group (and when it started), port and ticket."""

    factory_id: str = ""
    ticket_id: int
    repository: str
    pgid: int
    pgid_started_at: datetime
    port: int
    started_at: datetime


class Review(_Frozen):
    """What the configured reviewer said of one request; `input_sha256` names the call it saw."""

    at: datetime
    session_id: str
    ticket_key: str
    tool: str
    summary: str
    input_sha256: str
    verdict: Literal["allow", "deny", "owner"]


class ActiveRun(_Frozen):
    """A run with no exit and whether its process still lives."""

    run: Run
    alive: bool


class RunHooks(_Frozen):
    """The commands that start a run's hooks: ask before a tool, tell, recall, guard rewrites."""

    permission: str
    tell: str
    recall: str
    rewrite: str


class SkillOffer(_Frozen):
    """Skill paths made visible at launch, without instructions or descriptions."""

    revision: str
    candidates: int
    offered: tuple[str, ...]
    inline: tuple[str, ...] = ()
    explicit: bool = False


class PluginSource(BaseModel):
    """A trusted checkout on the board host."""

    model_config = ConfigDict(extra="forbid")
    source: str = Field(
        min_length=1,
        max_length=4096,
        pattern=r"^(/[^\x00]+|https://github[.]com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+)$",
    )
    revision: str = Field(default="HEAD", pattern=r"^(HEAD|[a-f0-9]{40}|[a-f0-9]{64})$")


class PluginPreview(PluginSource):
    """One skill at a reviewed revision."""

    path: str


class Marketplace(PluginSource):
    """A workspace checkout with a stable alias."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")


class PluginLoad(Marketplace):
    """Replace one project's selection at the reviewed commit."""

    revision: str = Field(pattern=r"^([a-f0-9]{40}|[a-f0-9]{64})$")
    paths: list[str] = Field(min_length=1, max_length=128)
    stages: dict[str, list[Literal["spec", "build", "review"]]] = Field(
        default_factory=dict, max_length=128
    )


class SkillDetails(PluginSource):
    """Bound metadata reads to one page at a pinned revision."""

    revision: str = Field(pattern=r"^([a-f0-9]{40}|[a-f0-9]{64})$")
    paths: list[str] = Field(min_length=1, max_length=64)

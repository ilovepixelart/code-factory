# The follower

`src/code_factory/follower` is the board's loop. On every pass it ends finished runs, reads each
ticket's stage, decides which queued ticket starts next and files the tickets the board files by
itself. It owns the queue plan and machine presence reports. It reads ticket data and drives work
through other modules' services (`follower/ports.py`, `follower/service/neighbours.py`).
The service is `follower/service/`; the pure rules are `follower/rules/` (tests in
`tests/unit/follower/` and `tests/integration/follower/`).

The [factory loop](diagrams/factory-loop.md) diagram shows the pass and the start decision.

## Operating a shared board

Give each installation a unique `CODE_FACTORY_FACTORY_ID`. Open **Team → Swarm**
(`/swarm`, or `GET /api/swarm`) to inspect each machine's last report, agents,
repository readiness, workload and PostgreSQL connection headroom. Reserve room for
other applications and migrations when sizing pools. Each named board also uses
one dedicated connection for leader election.

A scan runs every 30 seconds. After 120 seconds without a report, measured by
PostgreSQL, the machine is offline. Its last report remains visible. Reconnect
the owning machine and reconcile active runs before transferring work. Expiry
alone never authorizes a second copy of a running agent.

Named boards wait for a fresh local report before dispatch. Keep Factory versions
and migrations aligned across machines. Commit repository check and agent settings
and dependency locks. Local slot counts and Git authors may differ. When online
checkouts disagree on settings or on root lockfiles for the same commit, resolve
the difference and wait for fresh reports. A missing tool or setup failure needs
repair on the affected host. Rerun its main check to clear the incident. A passing
peer cannot establish that the affected host has recovered.

The database stores a bounded, redacted tail of completed agent output for peers.
Full logs and worktree files stay with the owner. During an upgrade, drain work,
stop the boards, back up the shared database, migrate once, then restart all
boards on the same build and verify their reports before resuming dispatch.

## The loop

`FollowerService.run` never ends on its own. Each turn it asks whether this process leads, runs
one pass when it does, then waits `CODE_FACTORY_FOLLOWER_SECONDS` (default 5, never under 2) or
until `wake()` is called.

- **One leader per installation in each schema.** `Leader` holds a PostgreSQL session advisory
  lock for its Factory ID (`follower/repository.py`). A second process with the same ID cannot
  lead while that lock is held. Named installations take turns running scheduler passes under
  a shared transaction lock. Their agents can work concurrently after dispatch.
- **Steps run in the order of `STEPS`.** A step that raises a platform error or an `OSError` is
  logged, reported as failed and the rest still run. Each step is bounded by `STEP_S` (120 s).
- **`code-factory follower pass`** runs one pass now and prints what each step did.
  `code-factory follower plan` prints the stored queue plan.

## What a pass does

| Step | Does | Through |
|---|---|---|
| `collect` | ends the runs that finished and applies what each end sets off | `RunService.collect` |
| `keep_leases` | keeps the team's claims alive | `TeamService.keep` |
| `observe` | reads each ticket's stage from Git and ticket evidence | `StageService.observe` |
| `file_failures` | files a bug for a failing default branch and for a reverted merge | `CheckService`, `MetricsService` |
| `start_queued` | plans the queue, starts what may run, stores each ticket's note | `plan_queue`, `RunService.start` |
| `file_recurring` | files the repository's `[[recurring]]` tickets once per period | `rules/filing.py` |
| `file_scorers` | files the scorer tickets that are due | `JudgeService.scorer_firings` |

`tests/unit/test_diagram_pages.py` fails when the diagram and `STEPS` name different steps.

## Multi-repository tickets

In **New ticket**, open **Repositories**, search by name and check one or more repositories.
The first selection is primary. Use **Make primary** to change it. Save a group to reuse that selection in other browsers on this
Factory. Groups created in older browsers stay browser-local. Shared groups
store only the name and repository list. Per-repository instructions stay on the
tickets. Removing a group leaves existing tickets intact. **Verify repository setup** shows each repository's checks, tool
requirements and delivery mode. Set `ship = false` under `[agents]` for
repositories that should stop at local review.

The board creates all tickets in one transaction. Each receives the common
brief, its repository-specific instructions, a separate budget and a shared
group label. Keep that label for the progress displays under **Repositories** and
on each ticket. Work can start in parallel. Enable **Primary first** to have
the scheduler hold the other tickets until the primary reaches Review with
passing checks on its current commit or lands. The dependency is stored as
a `wait-review-CF-…` label. A missing primary needs attention. This order
applies to automatic starts. Each repository still has its own worktree,
validation and delivery. Combined deployment and integration testing require
a separate environment.

**Repositories** shows the current Factory's checkout readiness, configured gates,
delivery mode, latest matching main result and missing agent credentials. Use
**Inspect** to see tool checks and run verification. A passing main check
covers the configured command at that revision. Private package access and
service availability require checks that exercise them. Local automatic
dispatch checks the default branch, required executables and outstanding
environment incidents. Resolve setup incidents before retrying. Named swarm
installations additionally compare peer settings and capacity.

A local launch error leaves a diagnostic on the affected ticket. Remaining
tickets can use available capacity. An unexpected pass failure is logged and
reported to worker diagnostics, and the scheduler retries on the next turn.

## The queue

`start_queued` builds a `Card` per live ticket, sorts the ready ones and gives each a start or the
reason it waits (`rules/queue.py`). The reasons are stored in `follower_queue_plan` and shown on
the board cards and in the Inbox. Only notes that changed are written.

- **Ready** means work is due (a first Spec or Build run, a review, or a fix after a review), no
  run is active, no question is unanswered, the ticket is not halted, blocked or archived, and
  its budget is not spent.
- **Order** is priority, then reviews before other work, then rank, then the ticket number.
- **Holds are read in a fixed order** and the first one wins: an intake hold, a repair hold, a
  spec that is not ready, repeated empty Spec runs, a usage limit or a wait after failed runs,
  then the caps (the
  repository's `[agents] slots`, the board's cap over all repositories, the column limit), then
  the team's rule on which agent takes the card.
- **A start counts.** A ticket started in this pass uses a slot for the tickets sorted after it.
- **A refused start** records an owner action alongside its display note. The Inbox reads that
  decision directly. A capacity wait stays on the board.

## Limit the work spent on one ticket

Set any of these optional keys in the existing `[agents]` section of
`.code-factory/config.toml`. These example values apply to each ticket in the repository.

```toml
[agents]
ticket_tokens = 200000
ticket_seconds = 3600
ticket_retries = 3
```

If Review is held for owner action, the ticket shows when checks already passed on
the current commit. Resolve the recorded hold before starting more work. A passing
check does not replace the independent review.

All three limits use the ticket's full run history in PostgreSQL, including manual runs,
failed attempts and runs on other factories. Keep the same configuration in each checkout.
Each factory reads its own checkout when deciding whether to start work.

- **Tokens** count recorded input and output. A run or parallel batch already in progress
  can exceed the limit. The next start waits if usage reached the limit or an earlier run
  has no token count. Check that your runtime reports usage before enabling this option.
- **Seconds** add up the duration of each run, including overlapping attempts. The factory
  divides remaining whole seconds equally across a parallel batch and shortens each process
  timeout as needed. Missing or reversed timestamps block new starts.
- **Retries** count every run after the first in each stage against a single ticket allowance.
  For example, the first Spec and first Build use no retries. A second Spec and two more
  parallel Build attempts use three. Set this to zero to allow one attempt per stage.
  If Review requests changes, the next Build and the next Review each cost one retry.
  With a limit of one, a passing rebuild can still wait for Review. The hold names the
  waiting stage and the minimum `ticket_retries` value for that start. Raising this setting
  changes the limit for every ticket in the repository. Keep all checkouts in sync.
  A fresh comment clears an empty Spec pause but does not reset these counters.

The queue shows the reason for a hold and leaves the slot available to other tickets.
Manual starts use the same limits. Check missing usage or raise the relevant limit before
resuming. Existing dollar budgets and agent caps still apply.

## Measure recovery

Open **Analytics → Flow → Automatic retries**.
Use **By stage** to see where retries helped. The default comparison groups attempts
by the same agent, a different agent on that factory, or another factory. Different groups
can receive different kinds of tickets, so differences in outcomes do not establish causation.

**Waiting for capacity now** lists up to five of the oldest unclaimed tickets waiting
for capacity on the current board. The clock starts at the recorded queue decision.
This live list is independent of the selected date range.

**Median gap between attempts** runs from the previous attempt's exit to the retry's start,
including retries still running. This gap can include owner input and other work. Use
the live capacity list to investigate current scheduling delays.

Expand **Recent failed retries** to inspect up to ten settled failures, newest start first.
Each entry links to the ticket and includes the run IDs, timing and observed failure.
A missing review verdict, for example, tells you what evidence was absent. Check the
ticket activity for the reason and any later recovery. The report excludes raw logs.

**Retry time** measures the retry itself from start to exit, excluding queue time. The
median and nearest-rank p95 use settled attempts with valid timestamps, including failures.
A small sample can make p95 equal the longest attempt. An unsuccessful run exited with an
error, was halted or limited, or has no recorded exit code. A clean exit without the required
stage result counts separately as missing evidence. Neither category includes pending runs.

The report counts each automatic retry with a recorded predecessor once. It uses the start
event in the selected range, even when the original run started earlier. Older runs without
a link and ordinary manual restarts are excluded. Pending attempts contribute recorded usage
but stay out of the settled denominator.

A successful exit needs supporting evidence. Spec needs a document write by that run or a
clean commit. Build needs verified committed work. Review needs a submitted verdict, including
a request for changes. These are stage outcomes. A recovered ticket may still need work
before merge.

Owner input counts retries with an owner edit, document write, review, comment, message
or answer during that retry. Help outside the factory is invisible. Costs and tokens count
the retry itself. A dash means no readings, and partial totals omit missing readings.

For the aggregate JSON, use `GET /api/recoveries?range=7d`. The supported windows are
`24h`, `7d` (default), `30d` and `90d`. The response includes `total`, `by_stage` and
`by_agent` with counts of missing cost and token readings. It includes no message text.

## Rules worth knowing

- The follower allows one retry after an empty Spec run. The retry prompt asks the agent
  to check existing documents and decisions, try a different approach and save the smallest
  missing part of the spec. If blocked, it should explain the evidence and avoid duplicating
  an open question. The handoff uses recorded outcomes and never copies private agent logs.
- A linked Build retry records `recovery_strategy=inspect` when it receives the
  ordinary inspection instructions.
- After two consecutive empty Builds on the same commit, the next permitted retry
  or ordinary single Build restart
  asks the agent to reproduce a missing acceptance criterion with a focused check before
  editing. The `run.started` event records `recovery_strategy=diagnose`. A changed head,
  unknown Git evidence, uncommitted edits or parallel attempts keep the ordinary handoff.
  Ordinary restarts preserve custom prompts and repair instructions. Only a linked
  retry records `retry_of`. This does not grant extra attempts or change the ticket budget.
- Three settled, serial empty Builds on the same observed commit pause automatic
  Build retries for owner attention. A different observed commit, a ticket or
  document edit after the last run, or owner guidance since its start clears
  this pause. An agent comment alone does not. Manual starts remain available.
  The existing failure cap, budget and other prerequisites still apply.
- With `escalate = true` under `[agents]`, a retry on the same installation prefers a free
  eligible agent with a different runtime, connection or model, then another agent with the
  same setup. This preference still applies after all eligible agents have failed.
  The original agent can retry if no alternative is available. Another installation
  uses its own agents, even when their names match. A newer run invalidates a queued retry.
- If the last two runs were consecutive,
  non-overlapping Spec successes with no commits or uncommitted changes, it pauses automatic
  starts for that ticket. Missing Git evidence does not count as an empty run.
  An edit to the ticket or a document, a comment, a message or an answer since the first run
  started clears the pause. You can also start a run manually. The decision uses shared history
  across installations and appears in the Inbox without reserving an agent slot.

- A ticket whose newest runs failed in a row waits `retry_wait` after the last end: 10 s,
  doubling, at most 300 s. After `FAILURES_CAP` (5) failures in a row it waits for the owner.
- A ticket whose last run ended on a usage limit waits until the limit lifts.
- The first Build run waits until the requirements and spec are ready. A fix after a review and
  a review are never held by that.
- A repair run is planned for an idle ticket in Build or Review whose head has a merge conflict
  in its open pull request, or failed checks on that same head (`service/repairs.py`). The
  evidence is read again right before the start, since the ticket may have waited for a slot.
- When Build exits successfully but the factory cannot verify a committed change, the next
  eligible Build asks the agent to inspect the branch and pending edits before trying another
  approach. A CI or conflict repair retains its specific instructions. The normal failure
  backoff, retry cap and ticket budgets still apply.
- A finished Review that omitted its verdict gets one retry on the same checked commit.
  The retry asks for an independent assessment and one `submit_review` call. A verdict or
  owner skip recorded before dispatch cancels the retry. Author exclusions still apply.
- For a recovery in Spec, Build or Review, the ticket's `run.started` event includes
  `retry_of`, the previous run ID. This links attempts even across installations.
- A recurring ticket is filed once per UTC day, week or month: its source
  `recurring:<title>@<period>` is the key. A failing default branch files one bug per breakage,
  not one per commit. Board-filed incidents are archived once the default branch passes again
  (`service/recovery.py`).

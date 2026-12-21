# The factory module

`code_factory.factory` answers "what did a cohort of work cost and how did it go": runs, pull
requests, cycle time, cost per pull request and scorer cards. Factory stores the owner's
explicitly recorded time and rate per merged pull request. Everything else comes from the
modules that own the facts through `factory/ports.py`.
Routes are in `factory/routes.py` (`/api/factory/*`); the figures are pure functions in
`factory/rules/`, each pinned by the hand-worked fixture in `tests/support/factory_values.py`.

## Providers

The factory reads runs and costs from Runs, pull requests from Delivery, and scorer answers from
Evals. Self-improvement joins explicit scorer failure links to Delivery’s recorded PR history. The composition root wires these providers to the factory's ports.
Flow reads its pull request chart from `/api/factory/prs/series`, using the same rolling UTC
range duration as the rest of Analytics. The chart groups outcomes by the date each pull request
opened. A provider failure returns HTTP 503 with the reason.

## Definitions that decide the numbers

- The Analytics UI opens on seven days. When a client omits the range from a Factory API request,
  the API supplies its own default.
- A range is half open `[from, to)` in UTC; default the 30 days up to now, at most 366 days.
- The cohort is the pull requests opened in the range. Delivery keeps each URL's facts when its
  ticket changes to another pull request. A merge after `to` still counts as merged for its cohort.
  A merge stamped after `now` counts as open.
- Upgrades recover the last snapshot for each ticket and older merges with both opening and
  merge events. Older replaced pull requests without enough evidence for an outcome are absent.
- "Merged in period" counts merges inside the range whenever the pull request opened, so it can
  exceed the cohort's merged count.
- Split each priced board run equally among its ticket's recorded pull requests that had
  not yet ended when the run began. Include later replacements and PRs outside the range
  so changing the date filter preserves each allocation. Runs after all PRs end remain
  ticket spend only. A closed pull request stops accumulating cost and
  repair requests at its first observed closure. A run with no recorded cost is unpriced.
  An explicit 0.0 is priced. Measurement spend covers recorded suite and judge costs. It totals
  the known portion when some measurements are unpriced and returns null when none are priced.
  Older default zeros had no evidence of measurement and are migrated to unknown. See
  [Recording a completed evaluation](agents.md#recording-a-completed-evaluation).
- A negative duration is dropped, never clamped to zero.
- For the PR opening cohort, complete means every applicable board run has a price.
  Partial means at least one price is recorded and at least one is missing. Medians and
  totals use recorded amounts, including partial amounts and estimates. A component with
  runs but no prices is unknown and returns null for both median and total. A component
  with no applicable runs is marked N/A. Efficiency by stage uses the run start date.
  Cost including owner time uses merges in the period with recorded time and complete run costs.
- Medians, not means; stage medians do not add up to the total median.

The numbers choose which runs to investigate; they do not prove a cause.

## Inspect one ticket's evidence

From the checkout, run `uv run python scripts/ticket_evidence.py REPOSITORY CF-1` using the
board's database configuration. The command prints a local JSON report from one read-only
database snapshot. It includes current intent, document versions, run attempts, produced
commits, check states and verdicts, review findings and decisions, repair rounds, and recorded
pull request history. Log paths identify local evidence files. The report can contain private
ticket text and findings.

The report separates memory selected by the recall budget from the entries in the final
formatted hook response. Each ticket-backed response records its character count, content hash,
and the IDs and hashes of included entries. On-demand searches record the IDs and hashes of
the rows returned on that page. These receipts describe what Factory returned. They cannot
establish whether a model acted on a lesson. Older runs can lack receipts. Use the run ID to
look up the launch harness and starting commit.

A check names a producer only when the same repository and ticket record that commit as a run
output. Multiple matching runs remain visible. A lost check has no verdict. A run exit code
describes the agent process, while a check verdict describes the checked commit.

The ticket's Checks panel links to the logs of every run on that ticket and repository that
recorded the checked commit as output. It shows “Commit producer unknown” when there is no
match. A run that only started from the commit does not qualify.

## Linking a scorer failure to a pull request

Send an authenticated `PUT /api/evals/improvement-links` with the tracked repository,
the numeric judgement ID of a negative scorer answer, and the URL already recorded by Delivery.

```json
{"repository":"sample","failure_id":42,"pull_url":"https://github.com/acme/sample/pull/17"}
```

A successful link or replay returns HTTP 204. The Factory summary shows the three newest PRs.
The Self-improvement tab reads `GET /api/evals/improvements` and loads 20 per page.
Expand a linked failure count to request the newest 50 negative scorer answers for that exact PR
from `GET /api/evals/improvement-failures`. The session link can outlive the session.
It follows observed Delivery state changes over the team socket. Delivery records the host PR title. Older PRs use the linked ticket title until
the next host observation supplies one.

## Benchmarks and Self-improvement in Analytics

### Benchmarks

Benchmarks reads completed evaluation receipts and groups runs by repository, suite, manifest
revision, stage, and score kind. Build results also share the same k within a group. Each
row shows the model, runtime, runner, setup, run count, and measured cost alongside the suite
scores. Failed tasks contribute to a completed suite. Interrupted suites do not qualify.

The selected Analytics range applies to completion time in UTC, including the start and
excluding the end. Results are ordered by completion time and then by record ID, newest first.
Loading another page retains the original bounds. The browser refreshes after a committed
benchmark change and reconciles its loaded pages on socket reconnect.

Ordinary evaluation receipts continue to contribute to Factory totals. A benchmark additionally
requires an immutable task and scoring manifest revision and a runner identity. Importing the
same receipt twice returns the same stored ID. Changing the contents under that ID is a
conflict. See [Recording a benchmark](agents.md#recording-a-benchmark).

### Self-improvement

A link identifies a negative scorer judgement and a PR already recorded for the same repository.
Its unique key is the judgement ID and the recorded PR URL. Several failures can point to
one PR, and replaying a link counts that failure once. The URL distinguishes PRs across
GitHub, GitLab, and Azure DevOps even when their display numbers match.

Evals owns the evidence and the associations. Delivery owns the PR history. Factory reads the
linked results through its improvement provider. Replacing a ticket’s PR keeps its earlier
links. The full page orders PRs by opening time and then URL, newest first, across all time.
Navigation back to Flow retains the selected Analytics range.

A committed link or change to a linked PR refreshes the open list. PR state shows the observed
delivery outcome. A subsequent comparable evaluation is needed to measure whether the scorer
result improved.

## Delivery effectiveness

The first two figures describe merged members of the opening cohort. Agent-only commits
uses Flow's commit classification matched by repository, native ticket and PR number.
Ambiguous or missing evidence stays unknown. An owner can still have reviewed the change.
The repair figure counts merges with zero recorded fix requests among merges
with known repair history. Requests include review returns, CI failures and merge conflicts.

Owner time uses PRs merged during the period, including earlier openings. Its median
includes every explicit entry, even zero minutes or a merge with missing model prices.

## Comparing builds, agents and lessons

Save one JSON report per ticket with the ticket evidence command above. Keep these
private files outside the checkout. For a fixed cohort, run
`uv run python scripts/build_outcomes.py /path/to/snapshots/*.json --scope full`.
Use `reached` or `fast` for a separate comparison of those check scopes.

The report separates first and subsequent Build runs. It groups results by UTC start
week, agent and model, and formatted memory entry. For the last produced commit it
counts the first decisive check in queue order with a unique producer. Missing and
ambiguous results stay unknown. Cost and duration include runs without verdicts when
recorded. Estimated prices are counted separately.

An emitted receipt wins over an omission on the same run. Repeated receipts count once for outcomes. The context totals count each emission,
including repeated entries, and show how many have a recorded character length.
An omission means the hook considered the entry and left it out. Neither group is a
randomized control. Use these results to choose routing or memory experiments on comparable
work. They cannot establish that a lesson helped, or that an agent performed better on
equally difficult tickets.

The delivery rows group each ticket by the UTC week of its last recorded merge. Ticket
spend includes all recorded runs started before that merge when every price is known.
Owner minutes require an entry for every merged PR. The two wait medians cover answered
questions and checks that started across these tickets. They describe individual waits,
which may overlap. A recorded revert is a follow-up signal. Defects fixed without a
revert are outside that count.

## Inbox recap

Open **Past 24 hours** in Inbox to request `GET /api/factory/daily`. The recap counts
distinct PRs merged and tickets with a merge in the rolling UTC window. It counts
board runs started during the same window, including runs still in progress. Spend
sums only known prices and shows how many runs were priced. Evaluation runs are
excluded. Opening the recap does not change the queue or approve any work.

## Weekly outcomes and owner feedback

Open **Analytics → Factory → Weekly outcomes**. Weeks start on Monday UTC.
Each row covers PRs merged in the selected range, including PRs opened earlier.
Choose a PR to record the number of times an owner had to intervene to get the change
delivered and how many defects surfaced after merge. A zero confirms none. A blank
clears the assessment. Corrections append to ticket activity. The latest owner report
for the same ticket and PR wins. Count decisions or corrective actions consistently
across teams. Use a consistent follow-up period when comparing post-merge defects.

Fractions show the number matching over the number assessed. A PR can have agent-only
commits and still require an owner decision. A repair is a recorded request before
merge, regardless of the author. Medians include explicit zeros. Unpriced PRs and
missing times are excluded from their respective medians. The Inbox shortcuts group
failures and blocked work, owner decisions, and review and delivery. These shortcuts
do not change queue priority or grant permissions.

## Measuring a prompt change

Run `uv run python scripts/factory_baseline.py REPOSITORY --days 90 --scope full`
against the board database. The read-only report selects tickets by their **first Build**
and includes their full histories through the snapshot. Its first and last weeks can
be partial. A zero-ticket result means no baseline is available. For hand-selected
samples use `scripts/build_outcomes.py` with the saved ticket reports instead.

The `prompts` rows group comparable runs by repository, ticket type, stage, agent,
model, first or later attempt, and built-in template fingerprint. The fingerprint uses
fixed placeholder ticket fields and the built-in stage task. Dynamic context, project
guidance and repair instructions affect length without changing the template label.
Custom prompts share the label `custom`. Older launches without metadata are `unknown`.
Neither is a controlled template version.

- Use `guidance_measured` and `median_guidance_bytes` to track the UTF-8 size of
  repository instructions, skill hints and selected plugin text at launch.
  A recorded zero means the launch included no project guidance. Older runs
  without a measurement are excluded from the median. Compare verified outcomes
  and actual token usage before drawing conclusions about cost or quality.
- Compare `prompts_measured` and `median_prompt_bytes` for complete UTF-8 launch
  prompts. This excludes later tool responses, provider scaffolding and chat history.
- Compare `tokens_recorded` and `median_run_tokens` for the whole run where reported.
  Token accounting differs by provider. Compare the same model and runtime.
- Check `median_usd`, estimated and missing price counts, and `median_seconds`.
  For Build, check `passed`, `failed`, `unknown` and `pass_rate` on the produced tip.
  Other stages have no Build verdict. An exit code alone cannot establish success.
- Compare similarly difficult tickets over the same follow-up period. Review changes
  to owner interventions, repair volume and escaped defects before adopting a shorter
  prompt. A change in bytes alone says nothing about quality or savings.

For lesson recurrence, supply `--lesson-rules rules.json` to `scripts/build_outcomes.py`.
Use a JSON object such as `{"lesson-id": "refund-limit"}` mapping each memory entry to
a stable review rule. The report checks new findings by the reviewer of the unique
first Build tip before the next Build. Skipped reviews, missing evidence and ambiguous
producers are excluded. At least ten reviewed first builds in each group and a difference
of at least twenty percentage points trigger a suggestion to review promotion (fewer
recurrences with the lesson) or rewriting and retirement (more). These are provisional
screening thresholds. No memory entry changes automatically.

### Measuring recovery after empty Builds

Run `uv run python scripts/factory_baseline.py REPOSITORY --days 90 --scope reached`.
The `build_recovery` rows include linked `inspect` handoffs after a settled empty
Build and restarts after two settled, consecutive empty Builds on the same commit.
They group attempts by task type, agent, model, runtime, template, context, memory,
recorded strategy and whether the restart was a linked retry. The `next_step` field
flags repeated unverified exits, failed checks or missing check evidence for review.
A single ticket can have several restarts. Missing launch events leave `linked` unknown.

The `verified_rate` is passes divided by passes plus failures on uniquely attributed
first checks of the recovery tip. With no decisive checks it stays unknown.
Compare the groups separately because their starting conditions differ.
The `tokens` and `usd` totals include settled attempts with readings. Check
`measured`, `priced` and `estimated` for coverage. The `empty_again` count requires
no commits and no pending edits. The `three_empty` count identifies attempts
ending a streak of at least three. It does not count actual scheduler pauses.

Use `unverified_again` to spot recurring failures. Its token total covers only the
attempts counted by `unverified_tokens_recorded`. Missing usage stays unknown.
Check `passed`, `failed` and `unknown` before judging recovery. An unverified exit
and an unknown check can describe the same attempt. Pending runs are separate.

The `diagnose` marker records a focused diagnostic handoff. If it repeatedly leaves
the same work unverified, review the acceptance criteria and the missing evidence
before spending more attempts. Older or unmarked restarts can include custom work.
Treat them as historical context only. Compare verified recovery on comparable
tickets before adopting a different strategy.

### Local review outcomes

For projects that stop at local review, read `efficiency.local_review` in the
baseline. Each ticket counts once. The report excludes tickets with pull request
history and keeps merge metrics separate.

- `ready` counts the last observed Review evidence on a known local branch with
  commits. Moving a card manually cannot establish readiness.
- `checked` requires the latest check in the requested scope on that exact head
  to have finished and passed. A new pending or failed check removes the pass.
- `passed` also requires the latest review verdict on the same head to be passed.
  A skipped review does not count.
- `median_spend_to_date_usd` includes all attempts for passed tickets where every
  run has ended and has a cost. Check `priced` and `estimated` for coverage.

These numbers describe the latest recorded snapshot. They do not authorize
delivery or replace a fresh verification of the working tree.

### Reviewing a candidate template

Run `uv run python scripts/factory_baseline.py REPOSITORY --scope reached --compare-prompts BASELINE CANDIDATE`.
Use two built-in template identifiers from the report. The comparison includes first
Builds with matching repository, task type, agent, model, runtime, launch context
and memory. The context fingerprint covers agent setup, permissions and rendered
project guidance, including selected skills and any referenced revision. The
memory fingerprint covers the lines selected at launch. Historical runs without
both fingerprints remain in totals and cannot support recommendations. Empty comparisons
mean there are no matched groups. The verified share reports how many runs produced
a decisive verdict. The pass rate uses only those verdicts.

The initial screening rule requires at least 20 decisive checks and at most 20% unknown
results per group. Overlapping 95% Wilson intervals are inconclusive. A clearly lower
pass rate triggers a regression review. A higher rate warrants promotion review only
when all prices and durations are known, prices are measured, and neither median
increases. Review also requires complete input token counts and no increase in
median input tokens. Inspect the ticket mix and downstream failures before acting. Historical
comparisons are observational. The report cannot publish or roll back a template.

Read `prompt_coverage` for the count of first builds excluded at each step.
A run with multiple missing fields counts only at its first missing field. The
`current` and `other` counts have complete identifiers but may still lack a
matched group or enough verified outcomes.

The report automatically compares `current_build_template` with each matching
historical built-in version in `recommendations`. This identifies the template in the
code running the report. Confirm it matches the deployed version before acting.

Add `--run-logs /path/to/runs` to measure input and output separately. Only logs
whose token totals match the stored run contribute. Each stage reports remaining
pricing gaps by model. To model missing costs, also pass `--rates rates.json`.
Use exact model IDs with USD per million tokens. For example, a fictional rate file
might contain `{"example-model":{"input":2,"output":5}}`. These estimates apply
flat rates across the period, preserve recorded zeroes and never update the database.
They cannot qualify a prompt for promotion. The report counts them in
`scenario_estimates` per stage.

Add `--lesson-rules rules.json` to evaluate lessons in the same read-only snapshot.
The memory report flags identical lines repeated in one hook response and entries
with multiple observed versions. Mixed versions prompt separate evaluation before
promotion or retirement. Missing content digests cannot establish equivalence.

## Tracking maintenance work

Run `uv run python scripts/change_trends.py /path/to/repository --days 90`.
The report follows Git's first parent and counts each integration once by UTC commit
week. Look for files revisited often alongside increasing median file and directory
counts. These measure the spread of a change across the repository. They cannot
measure code quality. Text churn includes additions and deletions. Renames are counted
as removal and addition. Binary touches are separate. Generated files and documentation
are included, so inspect the listed paths before deciding where to simplify.

The report also counts consecutive Build comparisons. After a failed tip with a
recorded set of failing test names, the next verified tip counts as a repeat when
the same set fails again. A pass or a different recorded set counts as a non-repeat.
Missing names or verdicts break the comparison. Only a digest of the set is stored
in check activity. The local queue hold also requires matching diagnostic lines
and two actual CI repair rounds.

`merge_checks` counts PRs with a recorded head and the latest completed local check
on that head in the selected scope by merge time. A pass only on another revision
is flagged for inspection. Hosted checks may independently verify the merge.
Unknown heads and absent evidence cannot establish that stale results were used.

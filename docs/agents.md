# Agents

The `agents` module keeps the agents and model connections of this machine, holds provider keys
in the operating system's credential store, and supplies the pure parts of starting an agent.
Runtimes are `claude` and `codex`.

## When an agent needs a decision

Before a run opens a question through MCP, Factory compares it with the last five answered
questions, the ticket requirements and spec, and active repository memory. A matching line
with two shared content words, or an exact match, sends references back to the agent.
This creates no inbox item. The agent can inspect the sources and continue. If the references
conflict or leave a genuine decision open, it can retry `ask_question` with `unresolved`
explaining the gap. Matching text never grants permission or selects an answer.

## Using an installed coding CLI

Start [Local mode](quickstart.md#local-mode), then open **Agents → Local harnesses** to see which
coding executables Factory can find on your machine.
For Claude Code and Codex, the page shows how many agents use each harness. Its setup button
opens an agent form with the harness selected. Discovery looks for executables on the server's
trusted PATH. It also detects `srt`, Pi (`pi`) and the Apple Foundation Models CLI (`fm`).
Pi and Apple Foundation Models appear for information when installed. Factory can dispatch
tickets to Claude Code and Codex. Account sign-in and model selection are separate steps.

On macOS, Factory checks the existing PATH first for Claude Code and Codex, then the trusted Homebrew
locations `/opt/homebrew/bin` and `/usr/local/bin`. This also works when a service starts Factory
without your shell profile. Codex still needs the sandbox runtime (`srt`) and Node on the service
PATH. Use **Agents → Local harnesses** to verify startup.

Open **Sessions → Startup logs** for recent queue holds, refused manual starts and failed
runs, including attempts that never created a session. A queue hold links to its last failed run
when available. Check the exit code, reported harness error and last recorded MCP tool. Use
**Open run log** for the original output. The last recorded tool may have succeeded.
A linked session shows entries for its ticket. While open, the panel follows the board's
WebSocket and reloads the log after reconnecting. The panel retains the latest 100 entries in
memory on this server and resets on restart. Queue and manual refusals also go to server stderr.

In Agents, choose Claude Code and leave the connection unset to use the machine's Claude Code
login. To use Codex with ChatGPT, sign in with `codex login`, create a `codex-login` connection in
Factory, and choose a model from the connection's account catalog. Factory checks availability
before it creates the run's checkout. Codex runs also require
`srt` on the Factory host. Assign the agent to Build and start a Build run on a ticket. Factory
creates an isolated checkout and records the run's output and reported token usage.

A Build must leave clean, fetched commits whose Git tree differs from the starting tree.
Factory queues the repository's configured checks against the fetched result.

## Connect a local model server

The **harness** is the CLI that edits files and runs tools in the ticket checkout.
The **connection** tells that CLI where to send model requests. For example, Codex
can run a Build ticket using a model served by Ollama.

1. On the Factory host, start the model server and load a model that supports tool calls
   and the API used by your CLI. Codex also requires `srt` on this host.
2. Open **Agents → Connections**. Check **Found on this machine** or add a connection
   using the address below. Use the address reachable from the Factory process.
3. In **Agents → Local harnesses**, choose Claude Code or Codex. In the agent form,
   select the connection and model, then assign the agent to Build.
4. Start Build on a ticket and inspect the run output. If the CLI starts but cannot
   use tools, check the server’s API support and the model’s tool calling capabilities.

| Server | Default address | Connection kind |
| --- | --- | --- |
| Ollama | `http://localhost:11434` | `ollama` |
| LM Studio | `http://localhost:1234` | `lm-studio` |
| llama.cpp | `http://localhost:8080` | `llama-cpp` |

In a container, `localhost` refers to the container. A server running on your laptop
may be invisible to Factory running elsewhere. See the [connection rules](../src/code_factory/agents/rules/connections.py)
for accepted addresses and runtime restrictions.

## Project skills

Commit a `SKILL.md` under `.agents/skills/<name>/` or `.claude/skills/<name>/` on
the default branch. Describe when to use it in the front matter. Both runtimes get
the same list of paths and descriptions. The agent picks a matching skill and reads
its instructions and supporting files from the revision recorded at launch.

No project configuration is required for discovery. To limit what Factory supplies,
set `[agents].project_guidance` in `.code-factory/config.toml`. An empty list disables
Factory discovery. This setting does not control a CLI's own skill discovery.
See the [frontend example](guides/frontend-team-pilot.md) for a sample skill,
manual invocation settings and catalog limits.

A connection determines which model the CLI talks to. The CLI supplies the tools
that read skills. Switching model providers within a supported CLI keeps the same
Factory discovery behavior. Factory cannot currently launch a bare model endpoint
or an arbitrary custom harness directly.

### Load skills from a plugin repository

Open **Agents → Skills**. Connect a trusted marketplace once per workspace
using a short name and either a public GitHub repository URL or the absolute
path to a Git checkout on the board host. Use a local checkout for private
sources and keep credentials out of URLs. Public imports fetch the default
branch without checking out files. The object cache stays in workspace state.
Connecting alone enables no skills. Existing project installations appear
automatically.

Choose **Browse skills**, check the project name, then filter by plugin or
search by skill name. Preview the Markdown and check the skills you want.
**Selected only** shows the pending selection. Each checked skill defaults to
**All stages**. Select one or more of **Spec**, **Build** and **Review** to
restrict it. Use **All stages** to remove a restriction. A ticket override can
narrow this set further. It cannot enable a skill outside its configured stages.
Save for the named project. Existing selections retain all-stage behavior until
explicitly changed.
Switch projects to choose a different set from the same marketplace.
**Copy selection from** copies matching eligible paths into the draft. Review
the destination revision and save to apply. Tool warnings are hints. They do
not verify that a plugin dependency is available.
Only instructions are imported. Bundled tools, scripts and hooks stay excluded.

Each project keeps its own pinned revision. After pulling changes locally,
choose **Check updates** to review local HEAD before saving. **Disable for**
clears one project's selection. Once no project uses the source, **Disconnect**
removes the workspace bookmark and leaves the checkout intact.

On an existing ticket, expand **Plugin skills**. Clear **Use project defaults**
to choose a subset or leave all unchecked to disable plugins. Save the ticket
selection before starting a run. Overrides are local to this board host and
follow source names and paths across updates. Re-enable defaults to inherit
newly added skills automatically.

The CLI shares these settings. Use a local Git checkout of a trusted public
or private plugin repository. Run these
commands from the tracked project's main checkout, with the same Factory state
directory as the board. Use `--project PATH` to target another checkout.

```sh
code-factory skills list ../team-plugins
code-factory skills load team ../team-plugins plugins/web/skills/accessibility/SKILL.md
code-factory skills installed
```

The list shows a commit ID and regular files matching `skills/<name>/SKILL.md`
at any depth. Review the instructions before loading them. Pass `--ref COMMIT`
to list or load a specific revision. Supply multiple paths in one load to select
several skills. Each successful load replaces that name's entire selection.
Use another name for another source. Run `code-factory skills remove team` to
stop including that selection in new runs.

Factory stores snapshots under its state directory, keyed by the project checkout
path. It leaves the project untouched. Moving the checkout requires loading again.
Updates to the plugin checkout have no effect until you reload. Each new Claude
or Codex run receives the selected Markdown inline, including when using a remote
model provider. Activity shows the source name, commit and path. Choose names
and content appropriate for your board and provider.

Use self-contained instructions. Factory skips installation of plugin hooks,
scripts, supporting files, agents and MCP servers. Loading rejects manual-only
skills and selections over 48,000 bytes including headings across all sources.
Project guidance and plugin instructions are additive. Setting
`project_guidance = []` disables both.

Automatic discovery ranks ticket title and label matches ahead of generic stage
matches. Paths with the same description share a hint. Each skill still has its
own invocation policy. Explicit selections retain their configured order.

When selected plugin instructions are identical, Factory can refer to the first
copy by source, revision and path. Stage and ticket filters apply before this step.
The 48,000-byte selection limit still counts the original instructions.

### Inspect skill selection

Open **Activity** on the ticket and expand **Project skills** under a run. The row
shows how many candidate files Factory found, which paths it offered, the revision
and whether the files were selected explicitly. An inline file was included in the
prompt. An offered file may have been listed only by path and description.

After settlement, **Read requested** means a Claude Bash or Codex command event
in the final MiB of the log contained a matching pinned Git read. The same path
counts once. Unlogged reads, native skill tools and earlier commands can be missed.
A read request can fail and does not establish that the agent applied the guidance.
The activity stores paths and revision identifiers without copying skill bodies,
descriptions or raw commands.

## Live usage and token limits

Set a token limit on a Claude Code agent to see reported usage on its card during a run.
Factory sends the CLI a per-run credential for the local telemetry receiver. When the
agent's reported usage on that ticket reaches its limit, Factory stops the run and records
the reason. Reports arrive after model requests, so the last request can exceed the limit.
If the CLI sends no reports, Factory cannot enforce the token limit while it runs.

Open the ticket on the machine running the agent to see tool counts and the time of the
last logged activity. Other machines sharing the database can see reported token totals
on the agent card. The run log stays on its originating machine.

## Runtime verification

Run `uv run --no-sync python scripts/replay_runs.py` during a fix round. Add `--base REF` to
replay the same four acceptance cases on a trusted Git revision and the working tree. Each
revision gets a separate PostgreSQL test schema. The cases use synthetic CLI events and report
the first mismatching checkpoint. A setup error or skipped case invalidates the comparison.

Add `--live` before merging a runtime change to run a real Build with each signed-in CLI on a
temporary Factory board. Each Build must make one commit and pass the fixture repository's
configured check. The fixture generates a fresh answer in the last of 2,000 skills.
The ticket asks for the current shipment schema identifier without naming a skill or
giving a path to its reference. Factory uses its standard Build prompt. The repository
check compares a hash of the answer. The test verifies that both logs reference the
skill and its supporting file at the default branch revision. Abbreviated Git IDs must
resolve uniquely. Pinned reads of unrelated skills fail the test. This opt-in trial
uses model quota.

When a review uncovers a recurring runtime failure, propose a memory entry for the reason behind
the correction and add a fixture that exercises the behavior. Use the scenario and checkpoint
to group repeat failures. Have QA review changes to acceptance expectations. Ticket-specific
held-back cases can use the existing private QA files.

## Fix-round cap trial

Use the pipeline evaluation runner to compare two and three CI or conflict repair rounds on the same
cases. The runner checks out the same commit twice, disables shipping, and sets each arm's
repository `[agents] fix_rounds`. The review round cap and all selected pipeline steps stay the
same. Exercise both caps through the follower in the isolated driver. Save the following as a TOML
manifest:

```toml
[fix_round_trial]
cases = ["intermittent-ci", "merge-conflict"]

[[setup]]
name = "cap-two"
fix_rounds = 2

[[setup]]
name = "cap-three"
fix_rounds = 3
```

Run the manifest from the project checkout. The driver path is absolute because the runner starts
it from the temporary checkout:

```sh
uv run --no-sync python scripts/eval_pipeline.py \
  /owner/fix-round-trial.toml /owner/fix-round-results.json \
  /owner/run-isolated-factory-cases
```

The driver uses `CODE_FACTORY_EVAL_CASES`, a JSON array of case IDs. Give each arm a fresh board
state and disposable database, replay the same initial history and inputs, and stop each case at
the same observation deadline. Use local or simulated delivery so the trial cannot ship live
changes. The driver writes one outcome per case to the path in `CODE_FACTORY_EVAL_OUTCOMES`.
For example, one row in the JSON array can be:

```json
{
  "case_id": "intermittent-ci",
  "state": "merged",
  "fix_rounds": 2,
  "agent_cost_cents": 120,
  "owner_cost_cents": 2500
}
```

The state is `merged`, `closed` (closed unmerged) or `open` at the deadline. Count the recorded
CI or conflict rounds, which use `fix_rounds`. Record actual run costs and price measured active
owner time at the same USD hourly rate in both arms. Use `null` for a missing cost and `0` for a
known zero. An unsuccessful driver or an incomplete or invalid report leaves the comparison
empty and makes the runner exit nonzero.

Use the same denominator of all cases in each arm. Check which cases merged under only one cap and
how many stayed open, then compare the total cost difference for cases with complete costs in
both arms. A positive `three_minus_two_cents` means three rounds cost more on those pairs.
Repeat with representative CI and conflict cases, consistent models and acceptance criteria,
and reversed arm order where provider timing may matter. Synthetic cases verify the reporting
and isolation only. Changing the default needs real runs with measurable outcomes and costs
under both caps. The current default is three.

## Recording a completed evaluation

After the runner completes a suite, save its actual result as a JSON receipt. Use a stable
identifier from the runner, such as its CI run and job ID, and the actual completion time with
a timezone. Import it on the machine that hosts the board:

```sh
code-factory eval record smoke --repository my-project --input completed.json
code-factory eval report smoke --repository my-project
```

Use the tracked repository name and the suite name on the command line. A build receipt has
these fields:

```json
{
  "receipt": "ci/8214/build",
  "recorded_at": "2026-11-20T12:00:00Z",
  "kind": "build",
  "setup": {"stage": "build", "runtime": "codex", "model": "measured-model"},
  "runs": 1,
  "pass_at_1": 1.0,
  "pass_k": 1.0,
  "pass_at_k": 1.0,
  "cost": 2.5
}
```

Replace the sample values with the runner's results. Rates are fractions from 0 to 1.
A review receipt uses `kind: "review"` and `caught`, `false_findings` and `failed` for
its rate, mean and failure count. You can include `tokens` and `task_runs` when you have
them. Report cost in USD from measured execution. Omit it or send `null` when unavailable.
Supply `0` only for a measured zero. Reimporting the same result gives the same stored ID.
The same receipt ID with different data is refused within a repository.

The dashboard totals recorded eval suite and judge costs inside the selected UTC window. The
receipt covers the suite's execution, and separately recorded judges contribute their own costs.
The import reads completed results; it does not start an evaluation or run a judge.

### Recording a benchmark

Use the same command and receipt fields for a completed benchmark. Add a
`benchmark` object with the runner identity and a SHA-256 digest of the exact task
manifest and scoring configuration used. For example, a build suite measured at k = 1
would include the following member in its receipt:

```json
"benchmark": {
  "revision": "sha256:dda7334894deedbc63d738256a12c09d8132e05fcbfeb60ce853603e485592a2",
  "runner": "ci-linux-x86_64",
  "status": "completed",
  "k": 1,
  "cases": { "passed": 10, "failed": 7, "skipped": 0, "cancelled": 0 }
}
```

Use the actual digest from the runner. Review benchmarks omit `k`. Report completed
suites even when individual tasks fail. Interrupted runs cannot supply a completed
benchmark receipt. Ordinary evaluation imports can omit the entire object.

When the runner reports case outcomes, include all four counts in `benchmark.cases`.
Count each case execution once across the attempts in the receipt. Include pending
or TODO cases under `skipped` and interrupted cases under `cancelled`. The board
sums these counts for the denominator. Report four zeros for a measured empty
suite and omit `cases` when the runner has incomplete counts. File-level pass
scores continue to use the task manifest.

Read a page with `GET /api/evals/benchmarks`. Supply timezone-aware timestamps in
`from` (inclusive) and `to` (exclusive). Results are newest first. For subsequent
pages, retain the same bounds and pass `next_cursor` back as `cursor`. A null
cursor marks the final page. To inspect the task evidence for a single completed
run, use `GET /api/evals/benchmarks/{record_id}`.

On the Benchmarks tab, select a baseline and a candidate under **Compare two runs**
within a suite revision. Each row compares the same task ID, role and
attempt number. If the runner records one task per test file, each row describes
that file at that attempt. A task present on just one side is labeled separately.
Receipts without task evidence still appear in the results table.

## State

| Table | Holds |
|---|---|
| `agents`, `agent_context_versions` | the roster in `position` order, each agent's owner context and up to 20 replaced versions |
| `connections` | name, kind, address and the name of the key (never the key) |
| `agent_model_checks` | one current result per agent, valid while its runtime, connection and model are unchanged |

Columns and constraints: `src/code_factory/agents/tables.py`. Every roster write runs in one
transaction under one advisory lock; probes and model checks run outside any transaction. A rename
first enters each rename guard's `frozen(name)` (the lock its own writers take, so a claim that read
the roster finishes its lease first), then asks `holds(name)` inside the roster lock, and leaves
`frozen` after the commit; each step runs under a 10 s timeout. The claims module must take that
same lock around its read of the roster and its lease, and register a guard whose `frozen` takes it.

## Keys

`CredentialStore` reads a key from `security` (macOS) or `secret-tool` (Linux) under the service
`code-factory`, then from the process environment. A value is never cached, logged, put on a
command line or in an error. `code-factory secret set NAME` stores it (the program prompts on the
terminal).

## Undo

A write returns an `UndoStep` holding the target before and after. `AgentService.undo` applies
the inverse only while the target is as it was left, else it refuses with a conflict.

## Starting an agent

`AgentService.kit` (`StartKit`) passes through every public rule the runs module needs; a test
fails when a rule file gains a public function the kit does not pass. Each rule file owns one
concern:

| File in `rules/` | Concern |
|---|---|
| `tasks`, `prompt`, `harness` | the five stage tasks, the three review roles' tasks, the review's guardrails, the prompt of a run and the inline section of a local build run |
| `codemap` | the map of tracked files by folder a Spec or Build run is given |
| `command`, `commands`, `hooks`, `settings`, `telemetry` | command lines, Claude Code settings and hook JSON, telemetry variables |
| `srt`, `places` | srt settings of the setup, checks, preview, git and contained-process work; state and lock folders, domains, commit identity |
| `mounts` | the checks container's command line and its mounts |
| `permissions` | what a request would do and which the board's policy settles |
| `fence`, `inherited` | the owner's context fence and redaction, the text normal form every fence uses (a run's nonce names each fence's end line; ticket text is NFKC-normalised, stripped of format characters and neutralised before it is fenced); the variables a run inherits (an allowlist, in or out of the sandbox) |
| `logs`, `limits`, `spending`, `progress` | readers of a run log: usage, usage limit, price and budgets, progress |

## Give an agent a checkable requirement

Describe what someone can observe and name the test that proves it. When a
rule has multiple plausible readings, include one worked example. For a
ticket about command names, a requirements row might look like this.

| ID | Requirement | Named check |
| --- | --- | --- |
| CF-7-R1 | Keep the text before the first underscore and lowercase it. For example, `IMPORT_HISTORY` becomes `import`. | `test_command_prefix` |

The built-in Build task asks for a second input, such as `EXPORT_AUDIT_LOG`
returning `export`. This catches a hard-coded answer and distinguishes
splitting at the first underscore from splitting at the last. The example
belongs in the existing row. It adds no new readiness requirement.

A run launched with an open question gets a reminder to check pending decisions.
Before raising a blocker, agents can call `list_questions` with `status="all"`
and follow `next_cursor` to find earlier decisions. If the owner already chose
a behavior, use it. If that decision is pending, finish independent work
and stop without repeating the question. If two incompatible behaviors remain and
the choice blocks delivery, ask once and explain what each choice changes.

## What the pipeline adds to a run

| Stage | Added | Where it is decided |
|---|---|---|
| Spec | the spec ends with a `## Blast radius` section (modules, files, interfaces, stored data, what could break); the code map and the same test patterns that Build uses | `rules/tasks.py`, `rules/codemap.py` |
| Spec handoff | keeps a new ticket in Spec until a successful run has left a readable branch, the required documents are ready, and there are no unanswered questions. The next run reuses the Spec clone. A completed ticket pinned to Spec reports that it needs an owner move to Build | `runs/service/flow.py` `spec_ended` |
| Build | waits in the queue until the requirements table names a check on every row and the spec's `## Blast radius` holds text, the reason shown as `spec not ready: ...`; a fix after a review does not wait; the code map; the run appends a `## Behaviour` section to `notes` (before and after, each row naming its test, then the changed files' coverage before and after where the project measures it), which opens the pull request's description with a line on the ticket's latest screen capture and its verdict, beside its capture of the same pages on the default branch (`code-factory shoot <repository> <ticket> --before`, taken while the board runs the default branch; it waits on no verdict) | `tickets/rules/documents.py` `build_gaps`, `follower/rules/queue.py` `spec_hold`, `delivery/rules/text.py` `behaviour_section` |
| Before Build | with `[agents] spec_reader = true`, a `read` run checks the requirements, spec and acceptance cases against each other before the first Build run, again after a Spec run rewrites them; with `plan_critic = true`, a `critique` run reads the Build's plan in `notes` once, after the first Build run ends. Each records routine corrections in ticket activity for Build and asks an owner question only when promised behavior, scope or authorization needs a decision; it is taken by an agent that did not write what it reads, with the review roles' read-only tools | `follower/rules/queue.py` `reader_due` |
| Review roles | each role of `[agents] review_roles` (`qa`, `security`, `tests`; another name is left out) runs as its own agent before the review, in the configured order, one at a time, taken by the review column's agents and never by the build's writer; a role is due until a run of it finishes after the latest Build run started. Its tools are read-only on the board (`whoami`, `get_ticket`, `list_activity`, `post_note`, `read_document`, `ask_question`, `list_questions`, `search_memory`, `get_checks`): QA can also call `get_qa_holdout`; each role records findings as notes and writes no document | `REVIEW_ROLES`, `follower/rules/queue.py` `roles_due`, `platform/mcp/policy.py` `ROLE_STAGES` |
| Review | the roles that ran, whose notes it carries into the `review` document; then the guardrails `sensitive_paths` and `large_change`: crossing one the requirements do not ask for is a blocker, which returns the change to Build | `role_notes`, `guardrail_note` |

The board also files bug tickets by itself (`follower` step `file_failures`): one per breakage
of a default branch's own checks, named by the commit that broke it (else the last that passed),
and one per reverted merge in the Flow range, each with `caused_by` the ticket it came from.
Before dispatch, a subsequent passing main check retires an idle board-filed main incident.
Tickets with a pull request, a merged change or an active run stay on the board. The archive
activity identifies the passing commit and the ticket keeps its original run history.

The tasks and prompts name only tools of the run-build tool list (`tests/support/golden/mcp`); a
test compares them. The settings and hook output is checked against the golden files in
`tests/support/golden/agents`.

Only the runtimes `claude` and `codex` exist. The previous implementation's builders for omp, pi,
opencode and acp (`omp_settings`, `acp_settings`, `pi_files`, `acp_hosts`, `opencode_config`) and
the log readers of those runtimes are not ported; `process_settings` is the srt profile of a
contained codex process, and `connections.agent_refusal` decides which connection a runtime takes.

## Automatic repairs

A confirmed CI failure or merge conflict on the current ticket branch can queue a Build repair.
The `[agents] fix_rounds` setting defaults to 3 and limits these repairs over the ticket's lifetime.
Factory attempts each cause once per commit. If the agent cannot launch, the reservation is
released. When the cap is reached, the queue shows the reason and the owner can take over.
Review returns use the separate `review_rounds` setting.

For a failed GitHub Actions check, Factory reads job evidence on the board when dispatching the
repair. The repair prompt includes the job name, URL, commit SHA and a short redacted diagnostic
when available. The agent can use this evidence even when its sandbox cannot access GitHub.

For local checks, the repair prompt uses the gate's build, environment and flakiness
diagnostics. When the same named pytest or Rust tests fail on consecutive checked commits
in the same scope and steps, the agent is asked to inspect the diff and try a different
hypothesis. A passing check breaks the sequence. Only the current log contributes quoted
text. This guidance does not change the repair limit or start additional runs.

Before another automatic CI repair, Factory checks for an unchanged local failure. It
pauses when two consecutive recorded CI repairs have left the same named tests and
diagnostic lines failing across three different commits. The queue explains the hold.
No new round is charged. Inspect the logs, then fix the cause or rerun the checks.
A passing check, different evidence, a different scope or missing logs cannot establish
this hold. The configured lifetime cap still applies.

### Repair evidence and owner decisions

The board compares named failures from TAP, Go, JavaScript test runners, pytest and
Rust test output when available. Other tools can report named TAP test points
(`not ok 3 - refund limit`). Ordinary check exit codes work regardless of language.
A job name or nonzero exit alone cannot establish a repeated test failure.

For hosted Actions, the repair launch records a digest of job names and diagnostics
without the job URLs or head header. A match on the preceding Build's CI repair on a
different head asks the agent to reproduce the failure and test a different explanation.
Hosted evidence alone does not pause a queue. The configured round cap still applies.
Reviewers resolve conflicting advice against the spec and tests first. When conflicting
interpretations change promised behavior, the final reviewer checks existing questions
and asks for one owner decision before submitting the verdict.

Each standard launch records prompt size and a template identifier in ticket activity.
See [measuring a prompt change](factory.md#measuring-a-prompt-change) for comparisons.

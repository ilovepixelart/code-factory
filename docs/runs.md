# Runs

`src/code_factory/runs` starts an agent on a ticket, keeps the process, ends it and records what
it left. A run is one attempt of one stage of one ticket: a row in `runs`, a process in a wrapper,
a log file and an exit file. The module also answers an agent's permission requests and runs a
ticket's live preview. The service is `runs/service/`; the pure rules are `runs/rules/`;
processes and files are `runs/adapters/` (tests in `tests/unit/runs/` and
`tests/integration/runs/`).

The [run lifecycle](diagrams/run-lifecycle.md) diagram shows every call of a start and an end.
[Agents and harnesses](agents.md) covers the agent's side: prompts, tools and sandbox.

## Three services

| Service | Does |
|---|---|
| `RunService` | starts, stops, collects and reads runs; holds and resumes every agent |
| `PermissionService` | settles a tool call an agent asks about: policy, rules, reviewer, owner |
| `PreviewService` | runs the repository's `[preview]` command in a ticket's worktree |

Other modules import `runs.service` and `runs.models`, nothing else. What runs reads from its
neighbours is a protocol in `runs/ports.py`, implemented in `service/neighbours.py`.

## Starting

`RunService.start` either returns the started runs or raises a `ConflictError` whose message is
the sentence the board shows. `start_refusal` answers the same question without changing anything.

1. **Guards.** Agents are not held, the stage has work for an agent, the ticket waits on no
   unmerged blocker.
2. **Spec checks.** A Build start first lets the checks module prove the requested expected
   failures.
3. **Claim.** The team module claims the ticket and picks the agent. The caller does not choose.
4. **Settings.** The agent's settings are probed. A start whose settings changed during the
   probe is refused.
5. **Budget.** The first spent scope refuses the start with its sentence (`rules/budget.py`).
6. **Tree.** The Git module gives the attempt its own clone.
7. **Row, token, process.** The row is inserted, a run-scoped token issued and the process
   spawned through the wrapper.

A failure after the claim undoes what the start made: the process, the row (ended with a code and
a bounded, masked reason), the token, a tree this start created and the claim (`_abandon`). A Build may start
several parallel attempts under one claim, from the ticket's own `parallel` or `[agents]
attempts`.

## Recovering a reused branch or a blocked clone

A setup hook failure or a blocked ticket folder can stop a start before a run
exists. The local scheduler waits 1, 2, 4 and 8 minutes between attempts. After
the fifth failure it waits for a manual start. Check the queue reason and the
setup log. You can start by hand as soon as the problem is fixed. This hold
belongs to the local scheduler process. A restart, leaving the queue or a
different intended run clears it. Database contention and stale claims do not
count as checkout failures.

A new clone can reuse a ticket branch from an earlier attempt. If setup fails
on that branch, the diagnostic compares the local branch and its selected base
without fetching. Ahead counts commits unique to the ticket and behind counts
commits unique to the base. This is a local observation at failure time. A
difference alone does not explain a setup failure.

Read the setup log first. If the package seed and lockfile disagree, use a
seed matching the ticket revision or review and integrate the intended base
while preserving ticket changes. Recreating the clone alone keeps the branch.

If an unrecorded folder blocks dispatch, check that no process still uses it.
Preserve the whole folder outside the worktrees directory, including hidden
files and uncommitted work. Do not run commands from an untrusted clone.
Inspect and recover any missing commits before retrying.

## The process

The agent never runs bare. `runs/adapters/runner/wrapper.py` starts it in a process group of its
own, redacts its output into the log, enforces the time limit and writes the exit code to the
exit file. So a run outlives the board, and a board that comes back reads how it ended.

- **Time limit:** the agent's `max_seconds`, else the repository's `run_timeout` (3600 seconds).
  The run's token lives 300 seconds longer.
- **Signals go to a group only when it is safe:** a pid of 1 or below is never signalled, and
  `ps` must show the process the board recorded (`rules/process.py`).

## Ending

The run keeper is the module's one background task (`service/keeper.py`). Every 2 seconds it
calls `collect`, and every 30 seconds it expires old permission requests, prunes decisions and
drops the rows of dead previews. It never signals a run.

- **`collect` is single flight.** It ends every run whose exit file or process says it finished,
  then runs the effects of every end not settled yet. A failed effect is retried on the next
  pass, so an end is applied once even across a restart.
- **What an end sets off** depends on the stage (`service/flow.py`): a Spec end publishes the
  branch once the documents are ready, a Build end queues the head's checks, a Review end
  applies the submitted verdict.
- **Process handles are temporary.** The board keeps a child until it has exited and cleanup
  has retired it. This preserves the exit code for collection even if the wrapper left no exit
  file. The registry retains only the last 64 retired exit codes for diagnostics. The database
  remains the source of run history.
- **A run that never recorded a process** is ended by the board after 60 seconds.
- **A stopped run keeps its work.** `stop` sends SIGTERM to the group, SIGKILL after the grace,
  and the unfinished work is saved in a ref.

| Exit code | Means |
|---|---|
| `0` | finished |
| `-15` | stopped |
| `-1` | ended and nothing says how |
| `-256` | the wrapper killed it at the time limit |
| `-257` | the board could not verify the Build's output |
| `-258` | command preparation or process launch failed before the agent ran, counting toward the failed-run cap |

The board shows one state per run: `running`, `finished`, `failed`, `stopped` or `limited`
(`state_of` in `rules/records.py`). `limited` is a run that ended on a usage limit.

If a launch fails, the Inbox links to **Review start options** on the ticket.
Check the failure reason and choose the next run's settings there. No process
started, so there may be no session or output log. The queue can still show
the recorded startup reason after a restart.

When the board sends an agent to repair a failed check, local and hosted
diagnostics are separate untrusted excerpts. Each has a 4 KiB limit on the
rows sent to the agent. The count above the excerpt shows how much was
included. Consult the original check log for the complete output.

## Holding every agent

`code-factory halt` (or `POST /api/agents/stop`) stops every active run and refuses new starts
until `code-factory resume`. The hold is one row in `agent_halt`: present means held.
`code-factory runs list` and `runs stop <id>` read and stop single runs.

## Permission requests

An agent's hook calls `PermissionService.request` before a tool runs and waits for the answer
(`service/permissions.py`). The [permission request](diagrams/permission-request.md) diagram
shows the path.

- **Order:** the board's policy, then the owner's standing rules, then the configured reviewer,
  then the owner in the Inbox.
- **The owner is waited for at most 540 seconds.** The waiter re-reads the row every 2 seconds,
  so an answer written by another process reaches it too.
- **Three policy refusals in a row go to the owner** with the policy's words.
- **Standing rules are adopted, never guessed.** A kind of request the owner always allowed
  becomes a suggestion, and the owner adopts it.
- Decisions are kept 90 days.

## Rules worth knowing

- A run id is 12 hex characters. The wrapper writes only an exit file of that shape, in the
  board's runs folder.
- At most 4 starts are in flight at once (`START_SLOTS`).
- A ticket whose run ended on a usage limit waits at least 300 seconds (`LIMIT_FLOOR_S`).
- A preview's command runs contained by the sandbox, in a group of its own, with its port in
  `CODE_FACTORY_PORT`. A ticket has one preview. Its link is never on the board's own host
  name, so the owner's cookie is not sent to it (`rules/preview.py`).

# Tests

## Where a test lives

A test lives in the folder of what it needs to run. The backend and the web app each keep their
tests in their own root, `tests/` and `web/tests/`, and each folder runs as its own suite.

| Folder | What its tests need | Runs |
|---|---|---|
| `tests/unit/<module>/` | nothing outside the process: no database, subprocess, git or network; they pass with no database configured | the gate, CI, `sh scripts/gate.sh --fast` |
| `tests/integration/<module>/` | PostgreSQL, the app over ASGI, subprocesses or git; the module's `conftest.py` lives here | the gate, CI |
| `tests/e2e/` | the real `code-factory` program, started as a process | the gate, CI |
| `tests/support/` | shared helpers, golden answers and fixtures, imported by name | |
| `web/tests/unit/` | Node only: no DOM (Vitest project `unit`, `pnpm --dir web test`) | the gate, CI |
| `web/tests/component/` | Vue components rendered into happy-dom (Vitest project `component`, `pnpm --dir web test:component`) | CI, affected fast checks, on demand |
| `web/tests/e2e/` | the served board in a browser (Playwright, `pnpm --dir web e2e`) | core workflows in CI, full suite on demand |
| `web/perf/` | page, API and agent start timings in Chromium (`pnpm --dir web perf`) | on demand |
| `web/tests/support/` | shared helpers of the web tests | |

The local gate defaults to three pytest workers. A multi-board recovery test launches
three boards per worker. Each test board allows three pooled connections and two overflow
connections. Nine named boards can therefore use up to 45 pool connections and nine listeners,
plus connections for migrations and test clients. On a shared database, run browser tests
separately or lower `CODE_FACTORY_TEST_WORKERS`. Fast checks inherit the same worker count
unless `CODE_FACTORY_FAST_TEST_WORKERS` is set.

Use `sh scripts/gate.sh --fast --base main` for a local change. Unit-only Python selections
skip database setup. Vitest selects affected component tests from the dependency graph.
Shared inputs can trigger the full gate. Local fast and full passes have separate caches.
Use `--force` to rerun unchanged inputs. Use `--diff-coverage` to include component coverage
when checking changed lines.

CI splits web static checks from web tests. Both must pass the required **Web** check.
Integration jobs balance files using timings from the last successful main push when
available. Without usable timings they partition files by path hash.

CI runs two Python end-to-end shards and three Chromium groups in parallel, each with a
separate database. The required **Backend e2e** check waits for all five jobs. Each browser
spec belongs to one group. Balance groups by total test duration from the Playwright logs. Coverage
can start once the Python and web coverage reports are ready. The browser selection in
`.github/workflows/verify.yml` includes ticket creation, the agent roster and skill selection.
It also exercises Git providers, repository setup, MCP, connections, agent context, line comments
and browser Back in dialogs. Provider and MCP tests use fake responses. Run the dialog tests
with the same isolated fixtures as the other browser checks.

One Chromium scenario is `web/tests/e2e/delivery_journey.spec.ts`.
It files a ticket through the UI, commits in its Factory worktree, and verifies the board's Build,
Review, and Merged states against a local bare Git origin. The GitHub CLI is substituted at the
process boundary so CI can exercise shipping and merging without a GitHub token.

A backend test that requests a database fixture (`settings`, `connection`,
`uow`, `app`, ...) belongs in `tests/integration`; one in `tests/unit` that starts needing one
stops the unit suite, which runs without a database.

## Measuring board performance

With the browser test prerequisites and a local PostgreSQL test database configured,
run `pnpm --dir web perf` from the repository root. Run it alone on an idle machine.
The command reuses the browser suite's build and disposable schemas. It adds 500 tickets
to the board sample, including 400 archived merges. The separate start test uses a
temporary Git repository and a fake harness.

Each page and API path gets one warmup and five timed reads. Page times include navigation
in a fresh browser context through the first visible content. They exclude context creation.
The start figure measures one manual request through the server's acceptance of the run.
The test prints milliseconds beside the limits in `web/perf/budgets.json` and writes
`perf.json` in Playwright's output directory. Keep the fixture, build mode and machine
load comparable when timing two revisions. Investigate failed reads before interpreting
the timings.

## Deterministic tests

The gate runs on a machine shared with other agents, at load averages of 70 to 130 and beyond.
A test that passes alone and fails there has a hidden dependency on how fast the machine is. The
rules below remove the dependency; none of them is met by a retry, a skip or a longer sleep.

1. **Synchronise on an event, never on a sleep.** Wait for what the code does (an
   `asyncio.Event` it sets, a task that finishes, a row or lock the database reports) under an
   `asyncio.timeout` that only a hang reaches. A `sleep` that "gives the other task time" is a
   guess about speed. A bounded poll of a state the system itself exposes is allowed (see
   `tests/integration/tickets/test_ticket_unit_locks.py`).
2. **The clock is injected.** A service that reads time takes a `clock`; the test passes a fixed
   one. A real clock turns a 30 s window into a race with the machine (the undo window in
   `tests/integration/undo/test_undo_concurrency.py`).
3. **Timeouts that bound a hang are large, timeouts that are the behaviour are short.** A limit
   under test (a lock wait, an expiry) is the input of the test and stays small because the
   outcome does not depend on speed: the lock is held, so the wait always ends in a refusal. A
   limit that only guards against a hang is far above any load. A subprocess under a tight limit
   gets one derived from a measurement, with the measurement and the date in a comment.
   That work is linear is asserted as growth, not as a budget: `tests/support/growth.py` compares
   the CPU time of four times the input with that of the input, measured back to back, so load
   cancels.
4. **State shared between workers is named per test.** Under xdist each worker has a schema of
   its own and advisory locks are keyed by schema (`platform/db/locks.py`), but roles, files in
   `/tmp` and ports belong to the whole database or machine: a name made with `uuid4` keeps two
   workers, and two runs on one database, apart.
5. **No background task runs on the shared connection.** The `app` and `guarded_client` fixtures
   build the app from `IDLE_MODULES` (`tests/conftest.py`): the modules without their `background`.
   A task with an interval (the team keeper, 5 s) opens savepoints on the one connection the
   fixture's sessions share, and a test that outlasts the interval under load has them interleave. A
   test of a task builds it itself, as `tests/unit/team/test_team_module.py` does.
6. **Unit tests do not reach the network.** In the web app, `web/tests/support/unstubbed-fetch.ts`
   gives every test a `fetch` that records and refuses a call, and fails the test that made one.
   A test that sends requests installs `stubFetch`. A real request to the test origin would
   fail whenever it liked, in a later test.
7. **Do not let a slow side effect be the synchronisation.** A test that passed because a
   failing request took long enough for a dynamic import to finish is a race. Wait for the
   thing itself (import the module first, await the load).
8. **Prove it under load.** Reproduce the failure with contention: several copies of the test
   run side by side (`pytest -n 3` in a loop of parallel shells) with CPU burners that end by
   their own timer. See it fail, fix it, then run it 20 times green under the same contention.
   Break the fix once and see the test fail again.

## SonarCloud on pull requests

The required Coverage and SonarCloud job waits for the native quality gate.
An A rating can still include a minor finding. The shared gate does not
require zero new issues, and this project cannot select a custom gate.

After a successful PR scan, `scripts/check_sonar.py` checks the public PR
summary for the exact head commit. A separate issue count by PR number alone
could belong to a previous push. Any bug, vulnerability or code smell fails
the job. Missing or stale data fails after four attempts. Check the analysis
revision and rerun the job if SonarCloud was unavailable. The script needs
no token and only runs when the scanner ran successfully.

## Replay a ticket without model credentials

Use a clean checkout on Linux or inside Ubuntu on WSL, with Git, uv and a
local PostgreSQL test database. Run the following from the repository root.
Set `CODE_FACTORY_DATABASE_URL` to a disposable database ending in `_test`.
The example assumes local authentication is already configured for the role.
Use the [setup guide](quickstart.md) for database setup.

```sh
uv sync --locked
export CODE_FACTORY_DATABASE_URL=postgresql+asyncpg://code_factory@127.0.0.1:5432/code_factory_test
out=$(mktemp -d)
uv run --no-sync python scripts/replay_runs.py --autonomy "$out/replay.jsonl"
uv run --no-sync python scripts/eval_pipeline.py --paired-recovery "$out/pairs.json"
```

The first command after setup runs four lifecycle checks, then repeats ten
checks grouped into seven scenarios three times. Expect 21 JSON lines and a
zero exit status. Each Git scenario uses a disposable bare remote. Confirm
that each case has the same starting commit across repetitions. The two
service-level scenarios have no initial Git revision.

| Scenario | Evidence |
| --- | --- |
| Complete spec | The checked and reviewed commit reaches the remote main branch exactly once without an owner starting the run. |
| Missing decision | Repeating the question returns the same ID. A separate test verifies that an answer clears the waiting state. |
| Empty spec | Three boards share one retry and pause until new input arrives. |
| Unverified build | The retry preserves unfinished work and commits a change that passes verification. |
| Missing review | Retry limits, reviewer independence and a late verdict are tested separately. |
| Exhausted retry budget | No extra launch occurs. A second ticket runs and leases clear. |
| Restart | Three boards settle one batch across a restart and accept another. |

The paired command runs the same empty Build twice in each configuration,
first off then on, then on then off. The local roster contains two builders
and a separate reviewer. The first attempt exits without a change. Either
builder can recover. Compare verified unattended merges over all attempts
for each setting. Treat an unmatched start, missing report or failed command
as an incomplete experiment. Elapsed seconds include fixture setup.

In the local pilot both settings reached two verified merges out of two.
Enabling escalation switched builders both times. Neither arm needed an
owner question or restart. The board, database, Git and MCP review are real.
Local scripts stand in for the agent and forge. This measures dispatch and
recovery behavior on one scripted failure. It cannot estimate model quality,
production merge rates or the benefit of moving work across machines.
Token use, cost and cost per merge are unknown. Keep escalation optional.

## Compare retry limits after a review return

With the test database configured, run both cases and save the evidence outside the checkout.

```sh
uv run --no-sync pytest --no-cov tests/e2e/platform/test_retry_budget_experiment.py \
  --junitxml=/tmp/retry-budget.xml
```

Check that both cases passed and both JUnit `initial` properties match. Each starts
from the same specification. A scripted reviewer requests a change, the builder
repairs it and checks pass on both commits. Only `agents.ticket_retries` varies.

| Retry limit | Reviews | Expected outcome |
| --- | --- | --- |
| 1 | 1 | The repaired commit waits for the owner. Main stays unchanged. |
| 2 | 2 | A fresh review approves the repaired commit. The local forge merges that exact commit. |

The repair Build and repeat Review each consume a retry. This experiment exercises
the board, MCP, Git and database with scripted agents. It demonstrates the policy
boundary on one ticket and cannot predict the cost or success rate for other work.

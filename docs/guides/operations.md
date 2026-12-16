# Operations Guide

Running the board day to day: what the process does, what it keeps outside the database, how to
watch it and what to do when it refuses to start.

For setup, backups and upgrades, see the [Quick Start](../quickstart.md). How requests are served
and guarded is in [api.md](../api.md).

---

## Follow a build into review

Open the ticket’s **Checks** section to find the verified commit and the run that
produced it. With automatic shipping and a checks command configured, the factory
waits for a passing result on the branch tip before opening the pull request.
If the branch advances, the running check shows the new commit beside the last
completed result. The ticket stays in Build while the replacement check runs.

In **Activity**, find the Review run and compare its checkout commit with the
passing check. Hover over the abbreviated commit for the full SHA or over the
run age for its UTC start time. The run’s **Log** link opens its output.

When a reviewer requests changes, open the ticket’s findings to see what the
builder needs to fix. The replacement commit gets its own check. While that
check is outstanding, the scheduler records the commit it is waiting for and
retries automatically. After a board restart, compare the next review’s SHA
with the passing check and inspect the original finding to see whether the
reviewer kept it open or marked it fixed.

## Verify what merged

On a ticket with a pull request, **Merge evidence** shows the commit that passed
checks, the last passing review, the owner-authorized merge attempt, and the
confirmed merge as those records arrive. An automatic merge has no owner
approval entry. Hover over a commit abbreviation to read the full SHA.

Both the ticket and Inbox merge buttons send the displayed pull head as
`expected_head` to `POST /api/tickets/{repository}/{ticket_id}/merge`.
If the pull changes before confirmation, the board returns HTTP 409. Refresh
the ticket and compare the new head with its checks and review before approving.

## The process

`code-factory serve` is one process on one port (`CODE_FACTORY_PORT`, 4000): the Vue app, the API
under `/api`, Swagger and the MCP server at `/mcp`. Nothing is installed into the operating system
([decision](../decisions/web-app-not-a-service.md)).

```mermaid
sequenceDiagram
    participant CLI as code-factory serve
    participant DB as PostgreSQL
    participant App as Lifespan
    participant Tasks as Background tasks

    CLI->>DB: schema check (refuses a database behind or ahead of the build)
    CLI->>CLI: bind the port, build every module's service
    App->>DB: schema check again
    App->>Tasks: each module's background work starts
    CLI-->>CLI: print "serving on ..." and the sign-in link
    Note over CLI,Tasks: on SIGINT, SIGTERM or end of stdin (CODE_FACTORY_STOP_AT_EOF)
    App->>App: on_stopping signals, then on_stop hooks, in order
    App->>Tasks: cancel, then wait for every task
    App->>DB: dispose the engine
```

| Phase | What happens | Source |
|---|---|---|
| Start | The Local and Server mode launchers migrate their own databases. `code-factory serve` checks the schema and refuses an incompatible revision | `scripts/start.sh`, `scripts/compose-entrypoint.sh`, `platform/db/schema.py` |
| Background | Each module with background work starts its tasks in the lifespan's task group; the modules are marked in the [feature map](../reference/feature-map.md) | `platform/web/lifespan.py` |
| A task fails | It is logged as `background task <name> failed` with the traceback; its siblings and the app keep running. Restarting `serve` starts it again | `platform/background.py` |
| Stop | The `on_stopping` signals run first (for example the broker and the session streams are told to stop), then the `on_stop` hooks (running checks drain, the follower lets go), then the tasks are cancelled; open requests get `CODE_FACTORY_SHUTDOWN_TIMEOUT_S` (10) seconds | `platform/runtime.py`, `platform/cli.py` |
| Agents | Runs outlive the board: stopping `serve` signals no agent process | `runs/module.py` |

Stopping agents on purpose is a command, not a restart:

```sh
uv run code-factory halt              # stop every agent and hold them until resume
uv run code-factory resume
uv run code-factory runs list --active
uv run code-factory runs stop <run>
```

## Probes

| Path | Answers | Needs |
|---|---|---|
| `GET /api/health` | `{"status": "ok"}` whenever the event loop answers | nothing; no session, no database |
| `GET /api/ready` | `{"status": "ready"}`, or `503` problem+json when the database does not answer `select 1` within `CODE_FACTORY_READY_TIMEOUT_S` (2) seconds | no session |

```sh
curl -s http://127.0.0.1:4000/api/ready
uv run code-factory db check     # database is at head (revision ..., data format ...)
```

## Logs

Every record is one JSON object per line on **stderr**: `time`, `level`, `logger`, `message`,
`request_id` and any `extra` fields, with `exception` holding the traceback. Stdout stays free
because `code-factory mcp` speaks the protocol on it. Records go through a bounded queue to a
writer thread, so logging never blocks the event loop. uvicorn's access log is off.
`CODE_FACTORY_LOG_LEVEL` sets the level (`INFO`). Source: `platform/logging.py`.

```sh
uv run code-factory serve 2>>~/.local/state/code-factory/serve.log   # the link stays on the terminal
```

The password never appears in a log, an error or a `repr`: the database target in messages is
`host:port/database`.

## Inspecting background workers

With the board open and signed in, visit `/api/health/workers` on the same address. The page
reports whether follower, delivery and issue intake are running, stopped, or have yet to start.
It retains the latest successful and failed scheduled passes in this process. A handled step
failure names the step, and an uncaught failure names its exception class. The service log carries
the details. A follower that is waiting for database leadership makes no pass. Deferred individual
pull requests and issues still use their own delivery log records. The timestamps start fresh on
process restart.

If PostgreSQL is busy or unavailable while the follower starts a run, look for a failed
`start_queued` step here. The follower retries on its next pass. A persistent failure calls
for checking database connectivity or lock contention in the service logs.

On a waiting ticket, the Status section shows the queue reason and the latest reported
scheduler pass from this board process. A full slot counts running or newly planned work.
The scheduler marks repository, board-wide and column capacity waits with
`queue_reason: "waiting_for_capacity"` on the board and ticket APIs. Factory retries these
on later passes. The Inbox stays quiet while the scheduler owns the retry. Existing queue
notes acquire the marker on the first scheduler pass after upgrade. A blocker must land, a spec hold names
the missing document evidence, and a refused launch reports its cause. The pass time is
shared across tickets. It can be absent after restart or on a process that is not the leader.

At INFO level, each refused dispatch logs the ticket, stage, reason and who acts next.
Search for `dispatch refused ticket=CF-12` to follow one ticket. A `next=scheduler` entry
means the next pass will check current facts. A `next=owner` entry records an owner decision
for the Inbox. Compare the next run ID, model and start time with the ticket’s run history.
Queue rows describe the latest pass and an Inbox read shows items that still need attention.

## Checking a repair after a restart

Start Factory with the same database, state directory and repository checkout. Delivery resumes
from the existing pull request. To trace a ticket, replace `CF-12` with its ID and run:

```sh
code-factory delivery events CF-12
code-factory stage rounds CF-12
code-factory stage show CF-12
```

The repair round names the commit that failed. The branch push and the passing review should
name its replacement. Compare the short commit ID printed by Factory with the head of the
existing pull request.
A recovered push records one `branch_pushed` event with the reason
`Recovered accepted repair push confirmed by origin`. The board still waits for GitHub to report
that same head on the pull request before it can merge. If origin is unavailable or the branch
has moved to a different head, Factory leaves the pending push in place.

If the ticket is still in Review, `code-factory delivery why CF-12` reports the merge decision
using a fresh read of the pull request.

If Factory stops while merging, it checks the recorded pull request, target branch and exact
commit after restart. A matching GitHub observation is recorded as a recovered outcome. The
attempt records who asked Factory to merge, and the observation leaves the GitHub actor unknown.
Incomplete ticket and checkout updates are retried after the remote pull request is merged.

## Agent worktree setup

Set `[agents] setup` and optionally `setup_timeout` in the main checkout's
`.code-factory/config.toml`. The command runs once when Factory creates a new agent clone. Its
default time limit is 600 seconds. It uses the repository's agent sandbox policy and its permitted
package hosts. It must exit successfully before the clone can be used. On failure Factory removes
the incomplete clone and keeps the setup log. An owner's linked worktree is prepared by the owner.

Each clone gets its own setup budget. The follower still bounds scheduling work to two minutes,
excluding time spent running setup up to the configured limit. Only one automatic dispatch pass
runs at a time. Boards sharing a database serialize starts to respect shared capacity. Collection,
lease maintenance and ticket observation continue while setup runs. Losing leadership cancels
the pending start.

Look for `setup.started` followed by `setup.finished`, `setup.failed`, `setup.timed_out` or
`setup.cancelled` in ticket activity. These events include the time limit and omit commands
and credentials. A setup timeout includes the configured limit and setup log path.

To exercise the old two-minute boundary in a disposable local test database, run
`CODE_FACTORY_TEST_COLD_SETUP=1 uv run pytest --no-cov tests/e2e/platform/test_review_merge.py -k complete_spec`.
This trial waits five minutes in setup before a simulated builder and reviewer deliver the ticket.

The `[agents] teardown`
key is reserved. Clone removal does not execute it.

## Ticket previews

`[preview] command` configures a preview on the ticket page. The board requires an isolated
preview runtime with its own listener and routing before it can start that command. The
current deployment reports this requirement on the ticket page and in the preview API.

## Files outside the database

Everything below lives under `CODE_FACTORY_STATE_DIR`. The default for plain `serve` is
`~/.local/state/code-factory`, the Local mode launcher uses `~/.local/state/code-factory-native`
by default, and Server mode uses `/data/state` in its named volume.

| Path | What | Written by |
|---|---|---|
| `runs/<run>.log` | a run's output, streamed by its process | `runs/service/base.py` |
| `runs/<run>.exit`, `runs/<run>.patterns.json` | the exit code the run wrapper writes; the patterns it redacts output with | `runs/service/base.py` |
| `hooks/<tree>.setup.log` | output of the repository setup for a new agent clone | `checks/service/__init__.py` |
| `previews/<ticket>.log` | a ticket preview's output | `runs/service/previews.py` |
| `checks/` | the checks command's logs, read back in the Inbox and on a ticket | `checks/adapters/logs.py` |
| `captures/` | screen captures waiting on the owner (`code-factory shoot`) | `screens/module.py` |
| `spool/` | session events the capture hook wrote, before the board ingests them | `sessions/rules/capture.py` |
| `capture-errors.log` | a capture the hook could not write, with the reason | `sessions/rules/capture.py` |
| `redaction.json` | the redaction the capture hook applies | `sessions/adapters.py` |

The capture hook runs in the agent's process, not the board's; it reads `CODE_FACTORY_STATE_DIR`
from its own environment, so a non-default state folder must be set there too.

`CODE_FACTORY_RELEASES_DIR` and `CODE_FACTORY_RUN_DIR` are validated settings that no code reads
yet.

## Process tuning

These are read from the process environment only, not from the env files
(`platform/config.py` reads the env files into the settings, never into `os.environ`).

| Variable | Default | Sets | Source |
|---|---|---|---|
| `CODE_FACTORY_STAGE_OBSERVE_SECONDS` | `30` | seconds between stage observations, never under 5 | `stages/module.py` |
| `CODE_FACTORY_FOLLOWER_SECONDS` | `5` | seconds between follower passes | `follower/module.py` |
| `CODE_FACTORY_DELIVERY_SECONDS` | `10` | seconds between delivery passes (intake polls every 15) | `delivery/module.py` |
| `CODE_FACTORY_PUSH_SECONDS` | `5` | seconds between push passes | `push/module.py` |
| `CODE_FACTORY_CHECKS_CONCURRENCY` | `4` | shared per-process capacity for ticket checks, default-branch checks and scheduled release verification. Queued checks take priority when a slot frees up. Must be a positive integer | `checks/module.py` |
| `CODE_FACTORY_HEAVY_WAIT` | `1800` | seconds a checks run waits for the gate's heavy-step lock (`gate-heavy.lock`) | `checks/service/command.py` |

The database pool (`CODE_FACTORY_DB_POOL_*`) and the timeouts are ordinary settings, listed in the
[environment settings](../reference/environment.md).

Scheduled and manual release verification for a repository share a PostgreSQL session lock.
PostgreSQL releases the claim when the session ends. An abrupt Factory process exit can leave
its verification command running independently, so verification commands should tolerate retries.

## The key broker

A run never holds a provider key. The broker serves a listener on `127.0.0.1` at a port the system
picks; a run sends its model requests there with its run token, and the broker sends them on with
the real key and relays the answer (`broker/service/forwarding.py`). A capped run gets a provider
key made with its cap as the limit, held in this process's memory only
(`broker/service/runkeys.py`, `broker/service/vault.py`). A sweep every
`CODE_FACTORY_BROKER_SWEEP_INTERVAL_S` (30) seconds deletes the keys of runs that ended.

```sh
uv run code-factory broker status    # live tokens and keys waiting to be deleted
uv run code-factory broker sweep     # one sweep pass now
```

## Security measures

| Measure | Where |
|---|---|
| The database password is read from the keychain when the URL leaves it out; it is a `SecretStr` everywhere | `platform/keychain.py`, [decision](../decisions/keychain-password.md) |
| Every `/api` path but the probes, reply links and hooks needs the owner's session; a change from another origin is `403` | `platform/web/guard.py`, [api.md](../api.md) |
| `/mcp` takes bearer tokens only: the owner's, or a run's bound to its ticket and stage and revoked at its end; 120 tool calls a minute each | `platform/mcp/`, `auth/` |
| A Content-Security-Policy with `script-src 'self'`: no inline script, no eval | `platform/web/`, [api.md](../api.md) |
| Provider keys stay in the operating system's credential store and the broker; a run sees a run token | `agents/`, `broker/` |

```sh
uv run code-factory sign-out          # end every owner browser session
uv run code-factory token list        # the owner's MCP tokens
uv run code-factory token revoke <id>
```

## Troubleshooting

Every error is one sentence that names the repair. The ones met at start:

| Message | Cause | Repair |
|---|---|---|
| `the database at 127.0.0.1:5432/code_factory is not reachable (ConnectionRefusedError: ...)` | A manually configured PostgreSQL instance is not running | Start the database configured in your environment |
| `http://127.0.0.1:4000 is already in use` | Another process already has the port | Open the running board if it is Factory, or use the port setting for your [setup mode](../quickstart.md) |
| `CODE_FACTORY_DATABASE_URL names no password and the keychain holds none for <user>: add it with security add-generic-password ...` | the URL leaves the password out and the keychain item is missing | the command in the message ([Quick Start](../quickstart.md#set-up-once)) |
| `the database has no schema yet; run code-factory db upgrade` | a new database | `uv run code-factory db upgrade` |
| `the database is at revision X but this build expects Y; ...` | the code moved on, or an older build runs against a newer database | back up, then `uv run code-factory db upgrade` ([Upgrade](../quickstart.md#upgrade)); or run the build that wrote the database |
| `the database did not answer the schema check within 5 s: it is busy, ...` | a migration or a long transaction holds the schema | retry; `CODE_FACTORY_SCHEMA_CHECK_TIMEOUT_S` sets the wait |
| `/` answers `503`: `the web app is not built; ...` | `src/code_factory/platform/web/dist` is missing | `pnpm --dir web install && pnpm --dir web build`; the API works meanwhile |
| A tab says `The board was updated; reload the page to see it.` | the board was rebuilt and restarted under it (`X-Code-Factory-Build` differs) | reload; the tab never reloads by itself |
| `403` on every `/api` call | no owner session in this browser | `uv run code-factory open`, or `sign-in` for a link |

## Paired local workspaces

Run one Factory process per PostgreSQL schema. Set
`CODE_FACTORY_WORKSPACE_PEER_PORT` to the other board's port on both
processes to show the sidebar switcher at `127.0.0.1`. The default of zero
leaves standalone boards unchanged.

| Workspace | CODE_FACTORY_DB_SCHEMA | CODE_FACTORY_PORT | CODE_FACTORY_WORKSPACE_PEER_PORT |
| --- | --- | --- | --- |
| Private | private | 4000 | 4001 |
| Public | public | 4001 | 4000 |

Give the two processes separate state and runtime directories. Run
`code-factory sign-in` with each board's settings and open both links once.
Switching opens the other board at its root, leaving the current repository
filter behind. Both processes continue to run jobs independently.
The two labels organize work. The same database user and operating system
account can still access both workspaces. Use separate accounts and access
controls when different people need different permissions.

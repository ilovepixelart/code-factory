# Run a Factory on each developer machine

Each developer runs a local board against the same PostgreSQL database and schema. Tickets, specifications, run history, and delivery records are shared. Each developer supplies a checkout, an agent roster, provider credentials, and a persistent local state folder. Access to the database is a team trust boundary.

## Connect two installations

1. Install the same Factory revision on both machines. On Windows, run the Factory and its agents inside WSL using the [Windows setup guide](frontend-team-pilot.md).
2. Set `CODE_FACTORY_DATABASE_URL` on both machines to the team's PostgreSQL database. Use the same schema. Set a distinct, stable `CODE_FACTORY_FACTORY_ID` on each machine, for example `alice-laptop` and `bob-workstation`. Supply these settings to the board, CLI, and MCP processes on each installation.
3. Run `code-factory db upgrade` once. On each machine run `code-factory track /absolute/path/to/project` with a local checkout of the same repository. The final folder name identifies the project and must match across machines.
4. Start each board with `code-factory serve`. Configure local agents and their connections on the board that will run them. Both boards can read the same tickets. Each scheduler uses its own tracked paths and available agents.
5. Back up the shared database and each installation's state folder separately. Preserve the `installation-id` file when restoring the original machine. A new developer or machine needs its own state folder and Factory name.

## Shared repository list

The repository switcher lists each name once across all installations in the same
schema, even before the first ticket is filed. You can file a ticket for a repository
that a teammate tracks. Only installations with a local checkout can run its work.
Use the same folder name for the same project and distinct names for unrelated projects.

Untracking a checkout removes only that installation’s registration. The name stays
visible while another installation tracks it or tickets still reference it.
Upgrade each board to see the shared list.

Verify both reports on [Team → Swarm](../follower.md#operating-a-shared-board) before enabling automatic work.

## Plan connection capacity

Each board has its own connection pool. The defaults allow up to 10 pooled connections
plus 5 temporary overflow connections per engine. Six boards can therefore use up to
90 pooled and overflow connections together, plus six dedicated leader connections. Allow extra room for notification listeners,
CLI commands, other services, tests and PostgreSQL reserved slots. Separate schemas
on one PostgreSQL server still share its connection limit.

Named boards hold new automatic agent starts and main checks if the combined
limits of online boards reach the server's non-reserved capacity, or if at most
one ordinary slot remains available. The next scheduler pass rechecks capacity.
Running work continues. Lower the pool or overflow limits if the warning persists.

Each named board checks the runtime and local credential requirements of named
agents before selection. Missing API keys and unreadable or malformed Codex
logins exclude the affected candidates. The Swarm page shows agent names only.
This local check makes no provider request. Use the agent's model check to verify
provider acceptance, permissions and model availability.

Before adding another board, run `code-factory db check --capacity` from a configured
installation. It checks the schema first, then counts clients across all databases on
that server, including idle connections. It excludes its own connection and subtracts
both kinds of reserved slots. If your login cannot classify every backend, the free
slot estimate is an upper bound. No session names or queries are printed.

Compare the estimate with the new board's pool limit and allow room for listeners
and other clients. This snapshot cannot predict peak demand or account for per-role,
database or external pooler limits. The command needs a free connection to run.
A low estimate does not change the schema check's exit status.

If PostgreSQL reports a connection limit, check how many clients are connected,
including idle clients. Run these queries using an account with monitoring access.

```sql
SHOW max_connections;
SHOW superuser_reserved_connections;
SELECT datname, state, count(*)
FROM pg_stat_activity
WHERE backend_type = 'client backend'
GROUP BY datname, state;
```

Stagger concurrent test jobs or use a dedicated test server. To reduce each board's
share, set `CODE_FACTORY_DB_POOL_SIZE` and `CODE_FACTORY_DB_MAX_OVERFLOW` before
starting it. Check for pool timeouts under representative load before rolling out
smaller pools to the whole team.

## Check the connection from both machines

File a ticket on the first board and open the same ticket on the second. The ticket ID and
description should match. The `track` command on each machine should have printed the same repository name
and that machine's own checkout path. If the ticket is missing, compare the
database and schema configured on the two machines. If the ticket is visible but work stays
queued, open its queue reason and check the eligible agents and tracked checkout on the machine
that should run it.

Each named Factory refreshes Git evidence only for repositories it tracks. If a teammate tracks
a different set of repositories, refreshing their board leaves your evidence intact. If a tracked
checkout moves or becomes unreadable, its Factory marks that evidence as unverified until it can
read the checkout again.

While a ticket has a primary worktree, the Factory that owns it updates the shared Git evidence
for that branch. A second checkout can lack the branch and still display the same stage. If the
owner is offline, the last recorded evidence remains visible. Reconnect the owner to refresh it.

## Stop, reconnect, and hand off

A stop requested on a peer board waits in PostgreSQL until the owner can act on its local process. Full logs and live preview addresses belong to that owner. For newly completed runs on named machines, peers can read up to 8,192 characters of redacted output in the shared database. Treat that output as team-visible and keep secrets out of logs. A ticket with an active run remains claimed when its machine disconnects. Restart the owning installation with its original state and checkout to reconcile the process.

If a machine disconnects after claiming a ticket and before attaching a run, another Factory can claim it after the 60-second starting lease expires. A late start from the previous owner is refused. Dirty worktrees remain reserved to their owner. Publish or preserve pending changes before removing an owned worktree or moving work to another machine.

Check verdicts and queue state are shared. A queued check resumes on its originating installation after restart. Each machine manages its own container slots and check logs.

## Require an independent reviewer

Set `[agents] review_other_model = true` on each participating installation. Factory
compares the reviewer with the models recorded for this ticket's Build runs across
all installations. Read uses Spec runs instead. A missing model on either side
holds the review. Agent names, busy state and capacity stay local.

Use the same explicit model identifiers on each machine. Comparison ignores case
and surrounding whitespace. Different provider aliases for the same underlying
model cannot be identified reliably. Changing a connection name alone does not
qualify a reviewer.

## Require a spec proof before dispatch

Keep the ticket out of the queue while setting up the
[owner request or receipt](development.md). On the machine holding those files run

```sh
code-factory checks register-spec CF-42
```

Replace `CF-42` with the ticket key. Wait for registration to succeed before
releasing the ticket. The first board to see the files also registers them
automatically. A peer cannot discover files that have never been registered.

PostgreSQL stores SHA-256 fingerprints. Verifier commands, paths and receipt
contents stay on the owner's machine. Keep the original files backed up. An
installation missing a registered file will hold Build and cannot reuse a passing
check to merge. Run the ticket on the original installation or securely provision
the same trusted files on another machine. Verify any executable independently
before allowing it to run. The first accepted receipt fixes the proof for that
ticket. Restore the originals if lost. For a different contract, use a new ticket.

## Convert an existing single-machine board

Stop new dispatch and finish active work on the existing board before enabling named installations. Back up the database and state folder. Existing checkout and agent registrations belong to the unnamed installation. Record its agent configuration first, then register each named installation, track its local checkouts, and configure its agents. Historical tickets and runs stay in the shared database. Once a named Factory has registered, an unnamed board cannot start against that database.

## Reproduce concurrent dispatch locally

The [development guide](development.md) explains the test database setup. With the project
installed and `CODE_FACTORY_DATABASE_URL` pointing at a disposable test database, run this from
the repository root.

```sh
uv run pytest --no-cov -n 1 tests/e2e/platform/test_shared_factory_recovery.py
```

The test starts three boards with separate state directories and clones of one local Git
repository. It sets `[agents].slots` to three in the test repository and registers one Spec
agent per installation. The default repository limit is one concurrent run. Raising it allows
more work at once but does not guarantee equal distribution across machines.

Each batch starts three tickets. A local CLI script records its working directory and waits.
The test kills and restarts one board with work in flight, then verifies that the original run
IDs settle, run tokens are revoked and claims are released. It holds each ticket before letting
the script exit because the script writes no spec and unfinished tickets can be scheduled again.

The default test runs two batches. Set `CODE_FACTORY_TEST_BATCHES=24` for a longer trial with
72 runs. This exercises local process recovery and shared database coordination. It does not
simulate independent hosts, a network partition or a live model provider.

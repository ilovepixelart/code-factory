# Checks

Before filing a ticket, choose **Verify repository setup** in the new-ticket dialog, or use
the setup report under the tracked repository during onboarding. Open `/tickets#setup` directly
to revisit setup after tickets arrive. Factory reads the last fetched
default branch (or the local default branch when no remote branch is tracked). The report
shows up to eight Node.js, Python, Go and Rust manifests, starting at the root. It also lists
recognized CI files, counts candidate skill files and shows your local check and sandbox settings.
Scanning does not install dependencies, execute scripts or change your configuration.

Factory estimates the primary language from the byte sizes of recognized source files. It
skips common generated and vendor directories. A tie or missing evidence leaves the language
undetermined. A recommendation covers one manifest. In mixed repositories, check that its
scope matches your ticket. Equally suitable projects at the same depth require manual selection
of the commands in your config.

**Apply and verify** saves the starter settings in the database and queues a check on the
reviewed commit in a clean checkout. Review the scripts first, including installation hooks.
Factory rechecks the preview before writing. It leaves existing files alone. A failed check
keeps the settings so you can adjust them in **Repositories** and retry.

Review any suggested commands in their project directory. For example, if the report shows
`pnpm run test` for `web/package.json`, you can save this in repository settings
once dependencies are available in a clean checkout.

```toml
[checks]
main = "cd web && pnpm run test"
```

Choose **Scan again** after editing your settings or fetching new commits.
When you click **Verify**, Factory queues the configured
`[checks] main` command against the default-branch tip in a clean checkout. The result shows
the commit, verdict, and diagnostic output for that attempt. For a project in a subdirectory,
set the command to enter that directory before invoking the test runner. Retry after correcting
the configuration. A successful main check verifies that command on that commit.


`src/code_factory/checks` runs the repository's own checks command on a commit and keeps the
verdict. The merge guards, the board cards, the follower's repairs and the commit status on
GitHub all read that verdict. The service is `checks/service/`, a `CheckService` built from one
mixin per concern; the pure rules are `checks/rules/`; files, processes, containers and locks are
`checks/adapters/` (tests in `tests/unit/checks/` and `tests/integration/checks/`).

The ticket’s Checks panel and evidence summary show the result for the recorded pull request
head. Its log and producer links come from that same attempt. A head awaiting its first result
has an empty panel, and earlier results remain in ticket history. A ticket without a recorded
pull request head shows its latest attempt.

For a merge, delivery looks up the latest eligible gate attempt for the shipped commit across
the ticket’s full check history. Its recorded tree must match the current Git tree. A newer
eligible attempt with no verdict leaves the merge waiting.

Only one local check can occupy a ticket’s slot. When a newer commit ships while that slot is
busy, a later delivery pass queues the shipped head once the older check ends. The pass reads
the stored run and pull request, so a board restart can resume this work.

## Try onboarding in a disposable playground

From a source checkout with the [development dependencies](../CONTRIBUTING.md) installed,
set `CODE_FACTORY_DATABASE_URL` to a local PostgreSQL database ending in `_test`.
Use a dedicated test database. The browser fixture uses a known test login and creates a
random schema, an isolated state directory and ten temporary Git repositories per round.

```sh
uv sync --locked
pnpm --dir web install --frozen-lockfile
pnpm --dir web exec playwright install chromium
pnpm --dir web playground
```

Choose **javascript**, review the proposed commands, then select **Apply and verify**.
Try **broken** for a failing test, **existing** for a preserved config, or **mixed**
to see how Factory selects the TypeScript project under `web/` alongside a Python project.
The **ambiguous** example has two equally ranked projects and leaves command selection to you.

**Reset playground** stops the sample, drops its schema and removes its temporary projects
before starting a fresh round. **Finish playground** cleans up and exits. Use these buttons
inside the Playwright window. Keep real repositories and credentials out of the playground.

For all verification scenarios, install Node 26 with npm, pytest, Go 1.21 or later, Rust
with Cargo and the sandbox runtime on the trusted PATH. A checkout in a shared temporary
directory needs a separate trusted installation of pytest. The Go recommendation places
its build cache inside the checkout so the sandbox can write to it.

Run the same scenarios unattended with `pnpm --dir web exec playwright test vue_onboarding --workers=2`.
Set `CODE_FACTORY_DESIGN_CAPTURES` to an absolute output directory to save screenshots.

### Check the environment before applying settings

Select **preflight** in the playground to see a missing container engine, a
dependency warning and a reminder about registry access. The sample uses an
intentionally unavailable engine. No registry login is needed.

Factory checks known executables on its trusted PATH, including host setup
tools when the main check runs in a container. Install missing tools on the
Factory machine. If you change its PATH, restart Factory, then select **Scan again**.
Factory repeats this check before creating starter settings. Missing tools
block creation. Existing settings remain available for manual verification.

The scan does not run scripts, install packages, read registry credentials
or test registry access. Finding a command does not guarantee a compatible
version, a working container image or all the tools used by a custom script.
Use **Verify** to test the configured check in a clean checkout.

## Format a Build and enforce quality before review

Save the commands your repository already uses in [repository settings](settings.md#repositories-and-git-providers). For example, a Python project that installs Ruff, ty, pytest
and coverage during setup can use the following settings.

```toml
[checks]
format = "ruff format src tests"
format_check = "ruff format --check src tests"
lint = "ruff check src tests"
typecheck = "ty check src"
command = "coverage run -m pytest"
coverage = "coverage report --fail-under=90"

[agents]
sandbox = true
review = true
fix_rounds = 2
```

Choose a coverage threshold appropriate for your project. A JavaScript project can use
Prettier, ESLint, the TypeScript compiler and its own test scripts in the same fields. Each
command runs from the repository root in a separate shell. Install the tools before Build
and make them available in the verification snapshot. Use a script for multi-command steps
and return a nonzero exit status on failure.

**Writing changes.** Only `format` writes to the primary Build clone. It requires the agent
sandbox, a separate read-only `format_check` and the normal `command`. Factory runs it offline
after a successful Build that committed changes and left a clean clone. It skips speculative
attempts and review checkouts. A change to a file touched by that Build gets a follow-up
commit. A dirty clone, unexpected file, staged edit, deletion or changed branch cannot be
automatically committed. Start with an already formatted repository or use a formatter script
that targets the changed files. A failed formatter stops the Build handoff. Check the
`hooks/<clone>.format.log` file in the board state directory.

**Checking the commit.** Every additional check is optional. When any is set, keep
`command` as the test step. Factory runs the configured format check, lint, type check,
tests and coverage in order in the same isolated snapshot. It stops at the first failed
step. A bug-fix blueprint runs its sealed regression first. The normal check timeout applies
to the combined gate. The formatter gets its own timeout of 120 seconds unless
`checks.timeout` is set. The fast and main scopes retain their separate commands.

**Repair and review.** The board uses local checks for these tickets. A generic remote
runner cannot attest to the configured steps. The next eligible Build repair receives
the failed step and masked diagnostics, including lint output without an error keyword.
[Repair limits](agents.md#automatic-repairs) still apply. A changed gate or commit needs
fresh passing evidence before review. Enable review for an independent review run and
configure a separate reviewer model if required. Repositories with only `command` keep
their existing workflow.

## What runs

| Scope | Command in repository settings | Used for |
|---|---|---|
| `reached` | `[checks] command` | the verdict the merge asks for |
| `fast` | `[checks] fast` | a quick check of a review fix, before the required one |
| `full` | `[checks] main` | the default branch's own run |

A run is contained unless the repository sets `[agents] sandbox = false`: in a container when
`[checks]` configures one, otherwise in the `srt` sandbox (`RunConfig.containment` in
`service/config.py`). `code-factory checks run <ticket>` runs a ticket's checks here and streams
the log. `show`, `list`, `main`, `verify`, `flaky`, `forget-cache` and `reconcile` are the other
actions (`checks/cli.py`).

### Node heap limits on WSL and other hosts

In repository settings under Checks, set Node heap mib or add this key to the
existing repository configuration. Leave it unset to preserve Node defaults.

```toml
[checks]
node_heap_mib = 1536
```

Choose 128 to 65536 MiB. The check shell appends `--max-old-space-size` to
`NODE_OPTIONS` for the required, fast and default-branch commands and their
children, including quality steps and sealed regressions. This works in a
container, the sandbox and direct execution. Setup, the separate formatting
pass, release verification, agents and the board keep their own environment.
A check that clears the variable or passes its own Node flags may override it.

The limit covers V8 old space per Node process. Total usage also includes
native memory, buffers, other processes and concurrent workers. If WSL still
runs out of memory, lower the test runner's worker count in the check command.

## How a run goes

1. **Queued.** A row in `check_runs` is the queue, the container turn and the heartbeat in one.
   A build run's end and a ship both queue the head.
2. **Admitted.** The supervisor starts queued rows up to `CODE_FACTORY_CHECKS_CONCURRENCY`
   (default 4), queued checks before due release verifications.
3. **Snapshot.** The checks run in a detached worktree of the commit that no run, session or
   person writes (`adapters/workspace.py`). It gets the ticket's build cache before the setup
   and gives it back when the checks pass.
4. **Judged twice.** The tree is read before and after the command (`adapters/judge.py`). When
   the commit or its tracked files changed in between, the run gives no verdict.
5. **Concluded.** The ticket gets a `checks` record, the commit gets a status on GitHub and the
   row ends (`service/concluding.py`).

No transaction is open across a subprocess or a Git call: rows are written before and after in
short units of work.

## Verdicts

- **A verdict belongs to a commit and its tree.** `verdict_for` in `rules/verdicts.py` reads
  only the newest record of that commit, of scope `reached`, whose tree id equals the one asked
  about. Anything else is `missing`.
- **No verdict is not a failure.** Exit codes -1 and 137 say nothing of the code. The commit
  status stays pending and the checks run again.
- **A run the system killed runs again once.** A second kill ends the checks, and the record
  carries both (`rules/kills.py`).
- **Transient failures share that one retry.** A ticket check with a registry transport error,
  DNS failure, full disk or explicit test rerun marker gets a fresh snapshot. A persistent
  infrastructure error keeps the check red without requesting code repair. Restore the
  environment and rerun checks on the same head. A repeated test failure can request repair.
  Ordinary assertion failures go straight to the existing repair policy. A passing retry
  after an infrastructure error does not file a flaky-test bug.
- **A failure while the machine slept is excused**, when the sleep time read before and after
  the run differs (`adapters/sleep.py`).
- **A cancelled run is lost,** writes no record, and its head is due again.

## Beyond a ticket's checks

- **The default branch.** A run of `[checks] main` is due on each new tip. When it fails, the
  commits since the last pass are searched for the merge that broke it, and the follower files
  one bug for the breakage (`service/mainchecks.py`, `rules/mainrun.py`).
- **Release verification.** `[release] verify` runs hourly while the newest release is inside
  its watch window, 7 days unless set, and files one bug (`service/releasing.py`).
- **Expected failures before Build.** When the owner configured the verifier and a ticket
  requests it, the spec tests committed on the branch are proven to fail before a Build run
  starts, and the Build head is checked against that receipt (`service/spec.py`).
- **Runners on other machines.** A runner can claim a head, keep the claim alive, give it back
  or hand in a result, which is recorded as the board's own only while it holds the claim and
  the pull request still has that head and tree (`service/remote.py`).
- **Worktree setup.** `[agents] setup` runs in a freshly made agent clone (`worktree_setup`).

## Rules worth knowing

- The keeper ticks every 30 seconds: after a heartbeat expires (60 seconds), a supervisor can claim a
  queued check that no process started. It uses the same check ID, commit and scope. A check
  already claimed for execution is marked lost on expiry. The keeper removes trees no live run names, starts due runs of the default branch and sweeps old
  runner offers (`service/upkeep.py`).
- The tree is read through its Git folder named on the command line, never through the `.git`
  file inside it. The checks run in that tree and could rewrite the file.
- A check's container is named, because killing the client leaves the container running. On a
  timeout or a cancellation the engine is asked to remove it by name.
- Around a container run the board takes the repository gate's heavy-step lock itself, since
  the gate inside the container cannot (`adapters/heavy.py`, `CODE_FACTORY_HEAVY_WAIT`).
- A log is served only when its name is one the checks module wrote, under `<state>/checks`.
- On shutdown the running checks get the shutdown timeout to finish, then are cancelled.

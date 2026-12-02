# Checks

Before filing a ticket, choose **Verify repository setup** in the new-ticket dialog, or use
**Verify checks** under the tracked repository during setup. Factory queues the configured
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

## What runs

| Scope | Command in `config.toml` | Used for |
|---|---|---|
| `reached` | `[checks] command` | the verdict the merge asks for |
| `fast` | `[checks] fast` | a quick check of a review fix, before the required one |
| `full` | `[checks] main` | the default branch's own run |

A run is contained unless the repository sets `[agents] sandbox = false`: in a container when
`[checks]` configures one, otherwise in the `srt` sandbox (`RunConfig.containment` in
`service/config.py`). `code-factory checks run <ticket>` runs a ticket's checks here and streams
the log. `show`, `list`, `main`, `verify`, `flaky`, `forget-cache` and `reconcile` are the other
actions (`checks/cli.py`).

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

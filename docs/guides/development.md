# Development gates and runners

`sh scripts/gate.sh` is the gate. It runs, in one chain, `uv lock --check`, `uv sync --locked`,
ruff, ty, the import contracts and the commit message check; then pytest with a coverage floor of
90% beside the web app's lint,
types, format, unused code and unit tests, and the web build last. The gate reports timings for
database setup, test execution and each web step.

Each gate invocation synchronizes dependencies into a fresh temporary environment.
It ignores inherited virtual environment targets and removes only its own temporary
directory on exit. The uv package cache can still be reused. Keep performance logs
outside virtual environments.

GitHub pull requests also require 90% coverage on changed executable lines, using the Python
and web reports from those same test runs. Each new production file must meet that floor.

```bash
sh scripts/gate.sh
uv run pytest --no-cov -n 4 tests/unit/tickets          # a subset
```

The local gate reuses a successful full run when the input tree and toolchain match. Use
`--force` for a fresh run. `--fast` tests the Python packages touched by the branch and runs the
Vue unit suite for web source changes. Module suites use four pytest workers by default
(`CODE_FACTORY_FAST_TEST_WORKERS` sets the count). Standalone test files run in one process.
The fast gate opens the test database only when it runs Python tests. Shared inputs trigger a full
run. The delta uses the merge base with the default branch. On a checkout without a remote, use
`--base REF` to check commits already made on `main` against an earlier revision.

Added skips, deleted test cases, and a net loss of assertion lines across changed test files
fail the delta check. A drop in one file produces a warning when the total is preserved, as
when tests move between files. Instruction files over 100 lines also produce warnings.
The gate scans for secrets when Gitleaks is installed.
Use `--secrets` to require Gitleaks, `--audit` to audit changed lockfiles, and
`--diff-coverage` to require 90% coverage on changed executable lines. `--semgrep RULES`
runs a local rules file and reports findings as warnings.
`--mutation` samples up to eight changes to Python expressions on changed lines after the
full gate. It negates booleans and comparisons and tests whether an ordered comparison includes
its boundary. For example, a test at 8 can distinguish `amount < 10` from its negation, but
only a test at 10 distinguishes it from `amount <= 10`. Each operator in a chained comparison
is changed separately. The checker runs the affected package suites in a disposable copy of
the committed candidate. A survivor means those tests passed with that change. An inconclusive
result means the baseline or mutated suite could not be evaluated. Both produce warnings.

GitHub's dependency audit checks only the lockfiles changed by a pull request. Pushes to
`main` and manually dispatched runs check all lockfiles.

Checks run on the Factory host or through its configured container engine. Independently deployed
workers polling a Factory server for jobs are outside the supported deployment modes.

The [container runner example](../../.code-factory/config.container.example.toml) uses a checks
container. Build its image on the Docker runner from the checkout root, and rebuild it when the
toolchain or a lockfile changes:

```sh
docker build -f .code-factory/checks.Dockerfile -t code-factory-checks:local .
```

The image build caches the locked dependencies and registry metadata used by pnpm's offline
supply-chain checks. The runner starts a fresh loopback PostgreSQL database inside each
network-disabled container. Both gates require Gitleaks. A review fix runs affected tests
first. A passing fast check queues the required full check for the candidate. Changes to
shared inputs make the fast gate run the full suite.

Activate the example as `.code-factory/config.toml` once both gates pass on the runner.
Factory's sandbox integration tests need a runner that supports the sandbox's own Linux
user and mount namespaces. The [host runner example](../../.code-factory/config.example.toml)
shows the commands for a provisioned host runner.

To opt this repository into advisory scans before merge, add either flag or both to
`[checks] command` in `.code-factory/config.toml`. For example, for a provisioned container
runner with Semgrep installed and a checked-in rules file:

```toml
[checks]
container = "code-factory-checks:local"
command = "sh scripts/gate.sh --force --secrets --semgrep .code-factory/semgrep.yml --mutation"
fast = "sh scripts/gate.sh --fast --force --secrets"
main = "sh scripts/gate.sh --force --secrets"
timeout = 1200
```

The standard checks image needs Semgrep added to use this example. Semgrep scans changed files
for up to 60 seconds. The mutation sample runs after the required gate passes, with a
180-second test budget. Allow time for the optional scans in the runner timeout. Findings and
scanner errors appear in the check log as warnings. Required gate failures still block merge.

For a Python check named by a spec, commit the test before Build and verify the expected red state
from an owner-controlled checkout. Repeat `--check` for each named test. The gate checks the sealed
files in the working tree and the Git index. Keep the receipt outside the repository in a location
the Build agent cannot write, and supply it from the trusted runner.

```sh
uv run --no-sync python scripts/gate_spec_lock.py seal /owner/spec-receipt.json \
  --check tests/test_example.py::test_new_behaviour "the new behaviour is required"
sh scripts/gate.sh --spec-lock /owner/spec-receipt.json
```

A trusted runner can also supply all expected failures in a TOML manifest outside the checkout.
Give each case its own entry with the exact expected assertion message.

```toml
[[checks]]
node = "tests/test_example.py::test_new_behaviour"
reason = "the new behaviour is required"
```

```sh
uv run --no-sync python scripts/gate_spec_lock.py seal /owner/spec-receipt.json \
  --manifest /owner/spec-checks.toml
```

For Factory-managed checks, place the receipt at `spec-locks/CF-<n>.json` in the board's state
directory before Build. Keep the agent sandbox enabled to protect that directory. Factory compares
the candidate's locked files with the sealed commit before the checks command and before accepting
a passing verdict for merge. Changes to the locked files block the candidate even if the checks
command passed earlier. Other test runners can supply the same receipt format. The `commit`
field names the sealed Git commit and the `files` object maps repository-relative paths to
their SHA-256 digests.

To have Factory run the expected-failure checks before Build, place a request at
`spec-lock-requests/CF-<n>.json` in the board's state directory. Commit the test files to the
ticket's branch first. Enable the agent sandbox and set a required `[checks] command` so Factory
can enforce the receipt on merge.

```json
{
  "argv": [
    "/owner/bin/verify-spec",
    "--check",
    "tests/test_example.py::test_new_behaviour",
    "the new behaviour is required"
  ]
}
```

Install the verifier and any scripts it runs outside the board state and the tracked repositories.
For pytest, point the installed wrapper at a trusted copy of `gate_spec_lock.py` and use its
`prove` command. The verifier runs against a disposable checkout with network access off, so any
test tooling and dependencies must already be available. It exits zero only when every named test
fails for its expected reason and emits one single-line JSON receipt. Factory validates the
receipt against the checkout and publishes it in `spec-locks` before launching Build. The board
reports the proof as pending while it runs and can launch the ticket on a later pass. Later starts
reuse the receipt while the request and sealed files agree. Factory pins the request and receipt fingerprints
when it sees them. Restore the original files if changed. On a shared database,
[register the requirement before dispatch](shared-database.md#require-a-spec-proof-before-dispatch)
so a peer cannot start before the owner board has seen the files.

To keep acceptance cases private until QA, put them in `qa-holdouts/CF-<n>.md` inside the board's
state directory. Enable the `qa` review role and use the board's normal agent sandbox, which
blocks Build's access to that directory. The QA run can read only its own ticket's cases through
`get_qa_holdout`. Use stable case identifiers so QA can report a failure without posting the
private inputs or steps to the ticket.

`scripts/eval_pipeline.py` compares settings in disposable checkouts of one commit. Define
each named `[[setup]]` and its `[setup.steps]` boolean switches in a TOML manifest. Switches
are `spec-reader`, `plan-critic`, `qa`, `security`, `tests` and `review`. Pass a driver
that starts an isolated board and measures the same cases in every setup. The runner disables
shipping and records the commit, selected switches, driver exit status, and elapsed time.

```sh
uv run --no-sync python scripts/eval_pipeline.py /owner/matrix.toml /owner/result.json /owner/eval-driver
```

Use a [paired fix-round trial](../agents.md#fix-round-cap-trial) to compare caps of two
and three on the same cases, with merge outcomes and measured agent and owner costs.

Tests run only against a database whose name ends in `_test`; each xdist worker migrates a schema of
its own. Work is test first, one behaviour at a time; the rules are in [CLAUDE.md](../../CLAUDE.md),
testing practice in [docs/testing.md](../testing.md) and async rules in
[docs/async.md](../async.md). Adding a module: [docs/guides/adding-a-module.md](adding-a-module.md).

### Interrupted checks

Use a scratch directory outside the checkout’s Python environment, including
when TMPDIR points through a symbolic link. The gate refuses recognized Python
environment roots before creating scratch files. It uses the resolved temporary
directory for child processes too. During preparation it signals the lock or sync
process group where available. On Linux the gate uses the system Bash when present
so that parallel jobs can have their own process groups even without a terminal.
On interruption of the parallel test
phase it allows fixture teardown, escalates to termination and finally forceful
shutdown, and reports the retained scratch path if cleanup cannot be confirmed.
Check for surviving workers before manually removing any retained directory.
A forced kill of the gate itself can bypass shell traps.

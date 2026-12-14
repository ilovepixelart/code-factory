# Verify a bug fix from reproduction to merge

A bug-fix blueprint is an opt-in workflow for a repository. The first profile
covers one defect that a named test can reproduce. For example, checkout shows
40 due after applying 25 in credit. With a total of 40, the expected amount due is
15. The regression test reads the amount shown at checkout.

## Set up one repository

1. Upgrade every participating installation and run `code-factory db upgrade`
   once on the shared database. Keep the agent sandbox enabled.
2. Copy [the bug template](examples/ticket-bug.md) to
   `.code-factory/templates/ticket-bug.md` in the tracked repository. Adapt it
   to the information needed for a useful reproduction.
3. Install trusted copies of [gate_spec_lock.py](../../scripts/gate_spec_lock.py)
   and [gate_delta.py](../../scripts/gate_delta.py) together outside the
   repository and board state. Use a Python environment with pytest and all
   required dependencies available offline. In the example the tools live in
   `/opt/verify` and the interpreter is `/opt/verify/bin/python`.
4. Add a profile to `.code-factory/config.toml` on the main checkout. Keep
   your existing required checks command if you already have one.

```toml
[checks]
command = "sh scripts/check.sh"

[[blueprints]]
profile = "bug-fix"
label = "ui"
regression = "/opt/verify/bin/python /opt/verify/gate_spec_lock.py candidate"
```

Only tickets of type `bug` with label `ui` match this example. Use `"*"` to
match every bug. Multiple matching entries hold dispatch. A repository with no
profiles keeps its existing workflow. Use `code-factory config check` to review
settings before enabling dispatch.

## Authorize proof once

On the board that will run Build, create
`blueprint-requests/<repository>.json` under the private state directory.
Replace `<repository>` with the tracked folder name. For a family of defects
with a fixed acceptance case, a request could contain the following.

```json
{
  "argv": [
    "/opt/verify/bin/python",
    "/opt/verify/gate_spec_lock.py",
    "prove",
    "--check",
    "tests/test_checkout.py::test_total",
    "total should be 15"
  ]
}
```

For different cases per ticket, use a trusted verifier that selects approved
cases from the snapshot, or provide a [ticket request](development.md) before
Build. An existing ticket request takes precedence. Factory copies a repository
default into private ticket state once. It never executes instructions extracted
from ticket prose. Keep executable paths and verifier choices under owner control.

For a shared board, provision the same approved configuration on every eligible
machine. [Register a ticket request before dispatch](shared-database.md#require-a-spec-proof-before-dispatch)
when another machine could start the ticket first. Generic remote check runners
cannot supply blueprint evidence.

## Follow the ticket

- **Spec** records the reproduction and commits the regression case. The first
  selection pins the profile version, label, regression command and required
  command by fingerprint. The database also records why the profile matched.
- **Build** starts after the verifier observes the expected assertion failure.
  A missing dependency, unrelated failure or skipped test cannot establish it.
  The owner receipt seals the test files. A change to those files blocks the fix.
- **Checks** run the same named cases on the candidate, then the repository
  command. The example runner requires one actual pass per case. A custom
  regression command receives the quoted case identifiers as arguments and
  must exit nonzero if any case is missing, skipped or failing.
- **Review and merge** require a passing result on this commit and tree with
  the pinned revision. Existing review, approval and delivery policies still
  apply. Restore the original settings or labels if they drift. For a different
  contract, create a new ticket and collect new evidence.

## Evaluate a pilot

Run `uv run python scripts/blueprint_history.py --label ui` from the Factory
checkout against a local board. Omit the label to evaluate all historical bugs.
The script runs a read-only query and prints aggregate counts. It uses current
ticket metadata and includes only tickets with runs. Questions and recorded
owner answers are counted once per ticket. A passing check can be from any
attempt. A historical match does not prove that the new verification would pass.

Compare like-for-like cohorts after rollout. Track unanswered questions, owner
answers, successful merges and failures separately. A lower question rate alone
does not establish that fixes improved.

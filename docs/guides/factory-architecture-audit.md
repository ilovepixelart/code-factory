# From one specification to a verified change

Architecture audit of v0.3.0, commit `ea182ac`. The designs below are proposals.
They do not introduce configuration keys or change dispatch.

**First protect review independence across machines.** Then pilot one reusable
workflow for a recurring kind of ticket. A team should be able to change the
machine doing the work without changing what counts as a verified result.

## What to reuse

Greenfield and Short describe investing in assets that can be reused within a
particular family of applications in [Software Factories](https://softwarefactories.com/TheBook.html).
Here the family is a recurring kind of change. A checkout bug and a database migration
both need a spec, an isolated change, evidence and review. They need different evidence.
The following translation to agent workflows is our design choice.

| Idea | What already exists | Smallest useful addition |
|---|---|---|
| Product families | Ticket types, labels, repository settings and agent filters | Group repeated acceptance obligations by kind of change |
| Factory schema | The [main loop](../follower.md), stages and review rules | Record the obligations selected for a ticket and why |
| Templates and reusable assets | Ticket and document templates, stage guidance and repository checks | Bind existing assets to an approved revision |
| Domain language | Requirements, acceptance examples and optional sealed tests | Map named requirements to independently verifiable outcomes |
| Feedback and reuse | Memory proposals, citations, evaluation receipts and benchmarks | Measure whether applying a lesson actually prevents recurrence |

Use the existing modular monolith. Keep policy in domain services and wire ports in
`app.py`. The frontend reads the HTTP API. Agents coordinate through MCP. Both
paths must reach the same checks, including manual starts and retries.

## Where a ticket changes hands

1. [Settings](../../src/code_factory/settings/rules/templates.py) resolves supported
   template names. [Repository configuration](../../src/code_factory/settings/models/config.py)
   already describes checks, automation, guidance, review roles, budgets and retries.
   An automation template files a ticket. It does not pin later verification policy.
2. [Follower](../../src/code_factory/follower/rules/queue.py) uses stage evidence,
   dependencies and available capacity to plan starts and explain holds.
   [Team](../../src/code_factory/team/service/claims.py) rechecks eligibility under
   the claim lock. A plan is advisory. A claim grants the right to start.
3. [Runs](../../src/code_factory/runs/service/starting.py) requests preflight before
   claiming, prepares the worktree and checks the actual head before launch.
   [Checks](../../src/code_factory/checks/service/spec.py) owns expected-failure
   proofs. A successful process exit alone cannot establish the required behavior.
4. Review findings can return work to Build. [Delivery](git-providers.md)
   applies provider-specific completion rules. A replacement commit needs fresh
   evidence. Azure Repos completion remains manual.
5. [Analytics](../factory.md) reads outcomes. Memory governs what future runs
   receive. An evaluation score grants no permission to change review or merge rules.

## Two findings that affect team mode

These findings describe the audited revision. The
[shared database guide](shared-database.md#require-an-independent-reviewer)
covers the subsequent changes and remaining limits on provider aliases and
registration before dispatch.

### 1. A peer build loses the different-model constraint at selection

**Observed at the claim service.** With `review_other_model` enabled, a local
builder and a local reviewer configured with the same runtime and model produced a
refusal. Changing only the completed Build run's Factory ID to a peer allowed the
reviewer to claim the ticket. This establishes a selection gap. The probe did not
execute a hosted merge.

[Claims](../../src/code_factory/team/service/claims.py) filters runs to the current
installation before constructing the selection request. That protects local agent
names from collisions. It also removes peer writers before
[the picker](../../src/code_factory/team/rules/pick.py) computes exclusions.
The [stored run](../../src/code_factory/runs/models.py) already has model, connection,
agent and Factory fields. The [run projection](../../src/code_factory/runs/service/neighbours.py) supplies
agent and installation IDs, but [TeamRun](../../src/code_factory/team/models/claims.py)
lacks the model identity used at execution. Looking up a writer in today's roster
also risks misclassification after a model change.

**Proposed correction.** Keep capacity, busy state and retry preference local.
Pass immutable writer evidence separately for the ticket under the existing claim
lock. Qualify agent names by installation and preserve identity across roster edits. Compare the effective model
used for that run, accounting for provider aliases. Never equate local connection
names across machines. If the policy requires a different model and identity is
unknown, hold with a reason. Keep the ordinary policy unchanged.

**Regression test.** Extend [claim tests](../../tests/integration/team/test_team_claims_service.py)
with the same two agents and one finished Build. Vary local versus peer origin,
same versus different model, renamed connections, missing history and a roster
edit after Build. Check both `start_refusal` and `claim_for_run`, including the
default-agent path. A rejected start must leave no lease. Prove a distinct qualified
peer can still review. Repeat for the other judging stages defined by `judging`.

### 2. A local specification request does not travel with the ticket

**Observed in an isolated service probe.** Two instances of the
[preflight fixture](../../tests/unit/checks/test_checks_prepare_spec.py) used separate
state directories and the same ticket and head. Keep the request only on A and call
`prepare_build` then `verify_build` on each. A invoked its verifier once and wrote a
receipt. B invoked it zero times and passed this step without a receipt. This tests
the local service boundary with fake Git and verifier ports. It does not show that
a complete peer run bypassed a required repository check.

The [shared database](shared-database.md) shares ticket documents. The optional
request and receipt live under local `spec-lock-requests` and `spec-locks`.
Absence means ordinary Build. A team cannot infer a shared obligation from one
machine's files. Until this is addressed, keep work requiring those proofs on a
single eligible installation and retain required repository checks.

**Proposed correction.** Store the requirement and digest in shared ticket state.
Keep executable paths, credentials and verifier commands local to a trusted
installation. A peer may rerun an equivalent approved verifier or defer to a capable
peer. Missing evidence on a required ticket must produce a visible hold.
Revalidate after claiming. Test a changed head, changed requirement, lost state,
concurrent proof publication and restart with two boards. Tickets without a
requirement must keep their current behavior.

## Five design decisions

### 1. Pilot one blueprint

Start with a frontend bug. Use a reviewed ticket template asking for reproduction,
expected behavior, affected view and regression case. Use existing stage guidance
for the Build and Review instructions. Keep the repository check mandatory.
Compare that with a migration requiring compatibility and rollback evidence before
generalizing the format.

If repeated tickets justify automation, resolve a repository-approved profile
from ticket type and labels in Settings. Store the selected revision and reason
with the ticket before Build. No match preserves current behavior. Conflicting
matches produce an actionable configuration error. A label change cannot silently
relax requirements on an active attempt. A new approved revision requires a new
decision and fresh evidence. Never accept executable commands from ticket text.

### 2. Turn acceptance examples into executable specifications

For a checkout ticket with a balance of 25 and a total of 40, require 15 due,
a zero balance and exactly one redemption when the same payment is retried.
Use a second scenario for two simultaneous requests. Agree on the business
outcome before writing assertions. A missing expiry policy is a product question.
A test command already in repository configuration is a lookup.

Have a trusted verifier demonstrate the relevant failure on the starting commit.
Keep its test files sealed, run the same cases on the candidate and associate each
result with the requirement, revision and commit. A missing dependency or timeout
is inconclusive. A changed assertion invalidates the proof. Preserve independent
review for behavior the test cannot express. Reuse [existing checks](../checks.md)
and the [spec preflight tests](../../tests/unit/checks/test_checks_prepare_spec.py).

### 3. Make memory evidence useful

[Memory](../../src/code_factory/memory_extras/rules/fields.py) already validates
source, guard, expiry, supersession and citations. [Scope](../../src/code_factory/memory_extras/rules/scope.py)
supports roles, labels and paths. [Budgeting](../../src/code_factory/memory_extras/rules/budget.py)
limits recall. A [missing citation](../../src/code_factory/memory_extras/rules/cites.py)
can be flagged as stale. Reuse those mechanisms.

For a repeated review finding, propose one lesson linked to the finding and its
verified fix. Record which later runs actually received it. Compare recurrence
among equivalent tickets, separating absent, expired and budget-excluded entries.
A stale lesson should return for review. Require explicit approval for a broader
scope. Keep repository details private by default. Test revoked and superseded
entries, citation deletion and isolation between unrelated repositories.

### 4. Evaluate routing before changing it

The [picker](../../src/code_factory/team/rules/pick.py) already filters roles,
labels, type, capacity, limits and reviewer independence. It normally takes the
first free eligible agent. Escalation can prefer a different model, then another
agent. Preserve those constraints. Compare a proposed ranking only inside the
eligible set, initially recording what it would have chosen without changing work.

Use [matched recovery trials](../../tests/e2e/platform/test_matched_recovery.py)
with the same revision, ticket and checks. Alternate trial order. Include every
attempt, timeout and missing receipt. Report verified merges, escaped defects,
owner interventions, elapsed time and cost per verified merge. Unknown cost stays
unknown. Scripted trials test dispatch. Real model comparisons need repeated
representative cases and comparable usage reports. Keep the existing order on
sparse data or ties.

### 5. Specialize installations without a second scheduler

Try two installations with different local rosters against one database. Give
one frontend builders and the other independent reviewers. Both need a trusted
checkout and access to the reviewed commit. Local paths and credentials stay local.
Use existing type and label filters first. Add capability matching only where
a demonstrated scheduling failure requires it.

Test two simultaneous claims, loss of a worker after checkout, a peer missing the
commit, exhausted ticket limits, stale evidence and a successful second batch.
A lost lease alone cannot prove a remote process stopped. Preserve dirty worktrees
and prevent duplicate delivery. Do not hold a claim transaction open during a
network fetch, verification or model call.

## Rollout and stop conditions

| Order | Evidence required to advance | Stop or roll back when |
|---|---|---|
| 1. Peer policy | Admission and claim agree for local and peer writers. Missing required proof is visible on either board. | An ineligible start succeeds or an ordinary ticket becomes blocked. Keep protected work on one eligible installation. |
| 2. Template pilot | Reproduce and repair one frontend regression, then restart between repair and review. Verify the new head and the original acceptance cases. | A changed assertion or stale result passes. Revert the template for new tickets and retain active obligations. |
| 3. Memory trial | Trace one approved lesson from finding through delivery to a later comparable ticket. | An unrelated repository receives it or a revoked lesson returns. Disable the broader scope. |
| 4. Routing trial | Baseline and candidate complete matched cases with all outcomes accounted for. | Quality declines, intervention rises or cost evidence is missing. Keep deterministic selection. |
| 5. Team pilot | Two installations complete distinct work concurrently and recover without duplicate claims or merges. | Ownership or model identity becomes ambiguous. Stop new dispatch and reconcile active runs. |

## How to reproduce the audit

Use the [development test database](../quickstart.md#bring-your-own-database) and
the test environment described in [testing](../testing.md). Against the audited
revision the following selection passed 1,101 cases.

```sh
.venv/bin/python -m pytest --no-cov -n 3 -q \
  tests/unit/follower tests/unit/team tests/unit/memory_extras tests/unit/checks tests/unit/settings \
  tests/e2e/platform/test_shared_factory_dispatch.py tests/e2e/platform/test_shared_factory_recovery.py \
  tests/e2e/platform/test_matched_recovery.py tests/e2e/platform/test_review_fix.py \
  tests/e2e/platform/test_review_merge.py
```

For the separate claim probe, start with
`test_the_flags_of_a_start_reach_the_pick` in the claim tests. Keep both roster
entries and the same model. Set `factory_id="remote"` on the finished builder
returned by `ended`. The expected refusal disappears on the audited revision.
The team service uses the test database with simulated roster and run inputs.
A remote run supplies no model through this port, so the precise finding is
a missing comparison. A different model on the remote machine would produce
the same observation.

For the separate spec probe, use the preflight fixture twice with distinct
temporary roots. Remove only the second verifier's request before running
either service. Compare verifier calls and receipt existence after both
service calls described above. The fixture substitutes the proof runner,
so this experiment measures admission rather than test correctness.

The baseline covers [shared dispatch](../../tests/e2e/platform/test_shared_factory_dispatch.py),
[restart and retry limits](../../tests/e2e/platform/test_shared_factory_recovery.py),
[review repair](../../tests/e2e/platform/test_review_fix.py) and
[merge identity](../../tests/e2e/platform/test_review_merge.py).
These tests exercise the current workflow. The peer-policy regressions above remain
separate acceptance criteria for implementation.

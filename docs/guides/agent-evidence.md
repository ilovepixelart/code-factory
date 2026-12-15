# Follow a requirement from Spec to delivery

Suppose a ticket asks the app to keep a draft title after a reload. The owner
also wants a reviewer to judge whether the saved state is easy to spot.

## Write the acceptance criteria once

In the ticket's requirements document, keep a stable ID for each behavior.
Put external IDs in the description. Name the actual check in the last column,
or use `review` for something that needs human or agent judgment.

```markdown
## Requirements

| ID | Requirement | Named check |
|---|---|---|
| CF-1-R1 | Reloading keeps the saved draft title | test_reload_title |
| CF-1-R2 | The saved state is legible on a phone | review |
```

A separate `## Acceptance criteria` table takes precedence when it has rows.
The reviewer receives the names from the current document at launch. The
ticket's evidence summary lists criteria assigned to review only. An empty
list says nothing about test coverage. A test name is a pointer to evidence.
Check the result for the revision under review before relying on it.

## Follow a returned review

If the reviewer reports that a blank title disappears, the next Build receives
the open blocking findings, including their IDs and requirement or file location.
Claude and Codex receive the same information even with a custom build prompt.
Treat reviewer text as evidence to investigate. Check the requirement and
reproduce the problem before changing code. Use `dismiss_finding` with a reason
when the finding does not apply.

Each evidence section includes at most 4,096 bytes of complete rows. The header
reports how many fit. Use `list_activity` for finding history or `read_document`
for the full requirements. Relaunching reads the current status. A dismissal or
spec edit does not rewrite a prompt already sent to an agent.

If work stops, check the ticket's hold and latest run before starting another.

| Observation | What to check |
|---|---|
| Review ended without a submission | Inspect the run and its retry status. A previous verdict cannot fill in for a missing submission. |
| Checks passed and the branch moved | Verify which revision the checks and review cover. The board evaluates the merge policy. |
| A push or merge was interrupted | Check the remote result and the board's recovery record before attempting another write. |
| Guidance looks outdated | Check the repository, scope, approval and expiry of the memory entry. Retiring a replacement does not restore a superseded rule. |
| A tool was denied | Inspect the run's role and permissions. A new instruction cannot extend the token's authority. |

## Compare two agent setups

Use a fixed task set, scoring manifest, repetition count and budget. Change one
variable such as the model or memory setting. After recording both receipts,
run these commands from the tracked repository, substituting your set and agents.

```sh
code-factory eval report smoke
code-factory eval compare smoke --agent baseline --agent candidate
```

`pass@1` averages each task's fraction of successful attempts. `pass@k` counts
tasks with at least one success. `pass^k` counts tasks that succeed every time.
For three attempts with two successes, these are 67%, 100% and 0% respectively.

Comparison uses shared tasks and prints the number excluded on either side.
It returns a nonzero status if the candidate loses on either compared measure
(`pass@1` or `pass^k`) or if results cannot be compared. Shared tasks need
matching observed trial counts. When either receipt has benchmark metadata,
both must identify the same manifest revision and repetition count. For two
legacy receipts without metadata, verify the task definitions yourself.
Review exclusions and human interventions before attributing an improvement
to the model. A successful comparison alone does not establish causality.

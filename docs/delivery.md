# Delivery

Delivery pushes a ticket branch, opens or adopts its review request, follows hosted checks and records the merge decision. The Git host determines which operations are available. See [Using GitHub, GitLab and Azure Repos](guides/git-providers.md) for credentials and provider-specific behavior.

The [delivery pass](diagrams/delivery-pass.md) diagram shows the steps and merge guards.

## Two background loops

| Loop | Period | Does |
|---|---|---|
| `delivery-pass` | `CODE_FACTORY_DELIVERY_SECONDS` (default 10) | `DeliveryService.run_pass`: the steps of `STEPS`, in order |
| `delivery-intake` | 15 s | `DeliveryService.poll_intake`: imports issues |

A pass is bounded by 300 s. A step that fails is logged and the rest still run.
`code-factory delivery pass` runs one pass now; `pulls`, `events <ticket>` and `why <ticket>`
read what delivery recorded. `why` exits 1 with the reason when the merge is not ready.

## Shipping

A ticket in Build or Review with a branch is shipped when its repository ships, which it does
unless `[agents] ship = false`. Shipping does not wait for the checks.

- **What is refused:** a branch with no commit, one that holds no code of its own, one whose tip
  is still the Spec commit, and one whose earlier failed ship of the same head still waits.
- **The secret screen** reads the branch name, every commit message and the changed paths before
  a push. A secret in any of them holds the push and records why (`_screen` in
  `service/shipping.py`).
- **An open pull request of the branch is adopted** rather than opened again, when it holds the
  same head. One holding another head is a recorded failure.
- **The shipped head is recorded.** It is the commit every later guard and the merge name.
- **New commits on a shipped branch** (a repair) are pushed by `ship_added`, only when they
  descend from the shipped head and from what the remote holds.
- **A pull request opened by hand** for a ticket branch is recorded by `record_opened`, read
  once a minute per repository. Pull requests from forks are left out.

## Merging

`merge_decision` in `rules/merge.py` is the one rule. It reads the recorded facts first, then a
live read of the pull request, and answers ready with the exact `gh` arguments or the first
failing guard's sentence. The merge passes `--match-head-commit` with the shipped head, so a pull
request whose head moved is not merged.

- **Automatic merges wait for the owner by default.** `merge_finished` merges on its own only in
  a repository that sets `[agents] merge_approval = false`.
- **An automatic merge also asks the policy** (`MergePolicyAdapter`): a change that
  `[agents] sensitive_paths` or `large_change` leaves to the owner, or a review the head still
  waits for, holds it. A hold that needs the owner shows in the Inbox.
- **An owner's merge** (`POST /api/tickets/{repository}/{id}/merge`, `code-factory delivery
  merge`) passes the same guards. It skips the retry wait and the policy hold.
- **One merge per ticket at a time:** each ticket has its own lock.
- **A merge GitHub already made** is recognised and recorded instead of failing.

## Retries

A failed ship or merge of a head is recorded with the time it may be tried again
(`rules/retry.py`). Only failures that read as transient (a reset connection, a timeout, an HTTP
502, 503, 504 or 429) are retried, after 5, 15 and 45 seconds. Any other failure is final for
that head until the owner asks again or the head changes.

## Issue intake

With `[intake]` set in the repository's `config.toml`, open GitHub issues and items from Linear,
Jira and Slack are filed as tickets (`service/intake.py`, `rules/trackers.py`). Each one is
imported once, ever: `delivery_intake` keeps the receipt. A tracker is read only when its token
was granted to that repository on this machine.

Jira and Linear read one page of up to 100 issues per intake pass. Each adapter translates its
provider response into ticket fields, relationships and a continuation cursor. Delivery saves
the cursor after importing the page. An interrupted page can be retried, and the last page
resets the cursor for the next scan. Changing the filter or credential starts a new scan.

Receipts identify a Jira issue by site and issue ID, and a Linear issue by workspace and UUID,
within the destination repository. On the first scan after upgrading, an existing receipt with
a matching URL acquires the provider ID. Later renames update the link shown on the ticket.
A parent or blocker reference can establish the target's identity before it is imported.
Only an issue returned by the configured intake filter creates a ticket. Linear reads all
pages of an issue's incoming relations before delivery files tickets from that issue page.
Conflicting identities cause the intake pass to report an error before advancing its cursor.

## Rules worth knowing

- `delivery_events` is append only. Its partial unique indexes make each record once-only, so a
  pass that repeats writes nothing twice.
- An open pull request is read from GitHub once a minute, and every 10 seconds for a minute
  after a push whose result is not settled (`refresh_pulls`).
- After a merge the ticket is marked merged and the main checkout catches up. When that local
  part fails, the merge stays pending and the next pass finishes it.

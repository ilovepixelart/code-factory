# GitHub, GitLab and Azure Repos support

Proposed architecture for Code Factory. The first release targets GitHub.com, GitLab.com and Azure DevOps Services Git repositories. GitLab Self-Managed and Azure DevOps Server need explicit instance configuration, authentication and version tests. Azure Boards intake can also serve teams that host code on GitHub.

## Where the boundary belongs

Local clone, checkout, worktree, commit and push stay in the Git module. Delivery owns review requests, hosted checks and completion. Today its merge rule returns a GitHub CLI command, its forge service creates PRs and publishes commit statuses, and its diagnostics adapter understands GitHub Actions jobs. The first change is to have the merge rule return an approved operation containing the repository, review ID, target branch, reviewed source SHA and permitted merge strategy. Keep the existing GitHub CLI validation inside the GitHub adapter. [Merge rule](../src/code_factory/delivery/rules/merge.py) · [Forge service](../src/code_factory/delivery/service/forge.py) · [GitHub adapter](../src/code_factory/delivery/adapters/gh.py)

Use Python protocols in delivery and construct three concrete adapters in the delivery module's existing composition root. Resolve the adapter once for each tracked repository. Keep cross-module hosting identity and link formatting in the platform layer so metrics, stages and memory can link to reviews without importing delivery services. [Delivery ports](../src/code_factory/delivery/ports.py) · [Composition root](../src/code_factory/delivery/module.py) · [Current GitHub URL helper](../src/code_factory/platform/text/github.py)

| Contract | Responsibility |
| --- | --- |
| Review requests | Find by source and target, create or adopt, read authoritative state, and request completion for an exact source SHA. Return completed, pending, stale head, policy blocked or unknown outcome. |
| Checks and diagnostics | Read results for a revision, publish Code Factory's own result and retrieve bounded, redacted failure evidence. Carry the source SHA and distinguish an integration-test merge commit from the reviewed source. |
| Issue trackers | Page external work items, check intake eligibility, preserve parent/blocker relationships and advance the cursor after durable import. Resolve independently of the Git host. Extend the existing tracker adapters. [Tracker adapters](../src/code_factory/delivery/adapters/trackers.py) |
| Incoming events | Authenticate the delivery, resolve its repository, deduplicate it and schedule a refresh for the affected review or work item. Delivery commits the refreshed state and the existing database-to-WebSocket path updates active tabs. |

## Identity and storage

Identify a repository by provider, configured instance and provider-issued repository ID. Keep its remote URLs and display path as metadata. GitLab nested groups and Azure organization/project/repository paths require provider-specific parsing. Resolve HTTPS and SSH forms and legacy Azure organization URLs to the same repository identity. Bind credentials to the configured instance. A URL pasted into a ticket must never select the credential destination.

Identify a review by repository identity and the provider's review ID. Store its link, head SHA, target ref, lifecycle, observed time and native policy explanation alongside the existing ticket association. Use the normalized policy states satisfied, blocked, pending and unknown. Unavailable evidence leaves automatic completion ineligible. Preserve raw provider status codes for diagnostics. Give work items their own stable source identity so one Azure Boards item cannot be imported twice through different URLs.

Add identity columns as nullable first. Read existing GitHub URL records through the compatibility path, backfill unambiguous identities on a successful provider read and enforce uniqueness after collision checks. Keep existing ticket links, historical delivery events, intake cursors and GitHub configuration working across upgrades. Unknown remotes can continue local Git work and expose hosted operations as unavailable.

## Provider differences that affect correctness

| Provider | Implementation and proof required |
| --- | --- |
| GitHub | Wrap the current implementation first. Preserve exact-head merge, draft and base checks, refusal to bypass protection, adoption of existing PRs, checks and diagnostics. Existing tests supply the baseline for the shared contract. |
| GitLab | Address merge requests by project and MR IID. Submit the reviewed SHA when merging. GitLab documents HTTP 409 when it differs from the source HEAD. Read mergeability and pipeline evidence separately. Some approval-rule endpoints require Premium or Ultimate. Expose the actual supported operations for the connected instance and token. [Merge requests](https://docs.gitlab.com/api/merge_requests/) · [Approvals](https://docs.gitlab.com/api/merge_request_approvals/) |
| Azure DevOps Services | Address Azure Repos PRs by organization, project, repository and PR ID. Read required policy evaluations and distinguish blocking from advisory policies. Scope external statuses to the relevant iteration where available. Microsoft's CLI sets the source commit when completing a PR. Prototype direct completion with Code Factory's recorded SHA and verify that a newer push causes rejection. Enable automatic completion only after proving that behavior and observing the final completed state. [PR update](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-requests/update?view=azure-devops-rest-7.1) · [CLI implementation](https://github.com/Azure/azure-devops-cli-extension/blob/master/azure-devops/azext_devops/dev/repos/pull_request.py) · [Policy evaluations](https://learn.microsoft.com/en-us/rest/api/azure/devops/policy/evaluations?view=azure-devops-rest-7.1) · [PR statuses](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-statuses?view=azure-devops-rest-7.1) |

Retain GitHub's existing authentication. For GitLab, support read-only setup separately from write access and account for project-token availability by tier. For Azure DevOps Services, use Microsoft Entra delegated authentication for interactive users and a service principal or managed identity for hosted workers. Azure DevOps Server has different authentication options. Store a credential reference in repository settings and resolve it only inside the provider adapter. [GitLab tokens](https://docs.gitlab.com/user/project/settings/project_access_tokens/) · [Microsoft authentication guidance](https://learn.microsoft.com/en-us/azure/devops/integrate/get-started/authentication/authentication-guidance)

## Events and retries

A hosted webhook cannot call the default loopback-only board directly. Offer authenticated webhook ingress where the operator has a reachable endpoint. Keep the owner UI and MCP on their existing bindings. For local-only installs, reconcile on explicit refresh, reconnect to an optional relay, or an existing delivery action. Show the last hosted observation time. The browser continues using its existing socket. [Local deployment](../README.md) · [GitLab events](https://docs.gitlab.com/user/project/integrations/webhook_events/) · [Azure webhook requirements](https://learn.microsoft.com/en-us/azure/devops/service-hooks/services/webhooks?view=azure-devops)

Persist incoming delivery identifiers and refresh work atomically. Duplicate or reordered events should converge on the latest provider state. Azure's merge-attempt event can precede actual PR completion. After a write times out, read the review by stable ID or source/target before retrying. Confirm repository, target and approved head before recording success. If completion is ambiguous, retain a pending operation for reconciliation. [Azure event semantics](https://learn.microsoft.com/en-us/azure/devops/service-hooks/events?view=azure-devops)

## Delivery sequence and acceptance tests

1. Extract and exercise the GitHub adapter with existing callers and old database records. Run the same provider contract suite for every adapter.
2. Deliver a GitLab vertical slice: track one repository, create or adopt an MR, observe CI, then merge an approved SHA. Test a new push between approval and merge, duplicate creation after timeout, missing approval permissions and delayed pipeline evidence.
3. Deliver Azure Repos read/status support. In a disposable Azure project, require a branch policy, approve commit A, push B and attempt completion of A. Require B to remain unmerged. Repeat with a failed blocking policy, an advisory failure and completion whose HTTP response is lost. Record the service/API version and resulting states.
4. Add issue intake and diagnostics independently. Test GitLab pagination and Azure Boards WIQL ID queries followed by batched work-item reads. Verify resuming after interruption and issuing a single ticket per external item. [Azure Boards work-item queries](https://learn.microsoft.com/en-us/azure/devops/integrate/quickstarts/work-item-quickstart)
5. Add webhook delivery tests covering duplicate, missing and out-of-order events, socket reconnection and an unreachable local installation. Expand hosted support claims only after the corresponding real-provider smoke tests pass.

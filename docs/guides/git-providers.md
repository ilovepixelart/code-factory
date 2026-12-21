# Using GitHub, GitLab and Azure Repos with delivery

Delivery selects the review provider from the tracked checkout's Git `origin`. The table lists the operations each adapter supports. GitLab.com and Azure DevOps Services have automated adapter tests and still need end-to-end validation against live projects.

| Provider | Example HTTPS origin | Review operations | Automatic completion |
| --- | --- | --- | --- |
| GitHub.com | `https://github.com/org/repo.git` | Create or adopt a pull request, follow checks and publish status | Uses the existing GitHub merge guards and the reviewed head SHA |
| GitLab.com | `https://gitlab.com/group/subgroup/repo.git` | Create or adopt a merge request, read pipeline state and publish commit status | Requires a passing pipeline for the reviewed SHA and a mergeable MR. A source change invalidates the merge attempt |
| Azure DevOps Services | `https://dev.azure.com/org/project/_git/repo` | Create or adopt an Azure Repos pull request, read blocking policy evaluations and publish status | Complete the PR in Azure Repos. Automatic completion is disabled pending live verification that Azure rejects a stale source SHA |

## Browse a private GitHub repository

In **Git providers**, select GitHub and enter the organization that owns the repository.
For a personal repository, enter your own username. Supply an existing token with read
access to the repository and select **Verify and save**. Use **Repositories** to choose
the saved connection and a repository.

The personal listing includes private repositories when the username matches the token
owner. Another user's listing is public. Add each organization separately. Factory
keeps the credential in the machine's credential store. Managed Git operations can use
it for pushes too. Grant only read access for browsing, cloning and fetching. Delivery
uses the provider access described below.

## Connect a checkout

1. Run `git remote get-url origin` in the tracked checkout. Confirm the host and full repository path, including any GitLab subgroups or the Azure project. Recognized SSH origins also work.
2. Give the process running delivery access to the provider. For GitHub, configure the `gh` CLI for that account or supply `GH_TOKEN`. For GitLab, supply `GITLAB_TOKEN`. For Azure, supply `AZURE_DEVOPS_ACCESS_TOKEN` (bearer token) or `AZURE_DEVOPS_EXT_PAT` (personal access token). Delivery prefers the bearer token when both are set. Configure Git push credentials separately for the checkout's SSH or HTTPS transport.
3. Use `code-factory delivery pulls` to inspect tracked reviews. For a specific ticket, `code-factory delivery events <ticket>` shows the recorded actions and `code-factory delivery why <ticket>` explains the merge decision. To trigger delivery, run `code-factory delivery pass`. This runs the normal delivery actions and can merge an eligible review.

## Scope

GitLab repair prompts can include up to three failed jobs from the reviewed commit’s pipeline. Delivery rechecks the merge request before using the job names and failure reasons. GitLab Issues intake, Azure Boards intake, provider webhooks and Azure failure diagnostics are planned separately. GitLab Self-Managed and Azure DevOps Server are outside the initial cloud scope. For the adapter boundaries, rollout order and live acceptance tests, see the [provider architecture](../git-hosts.md).

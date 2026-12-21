# Run one frontend ticket from Windows

Host the board, repository checkout, credential store and agent on the same Linux machine.
Windows developers can use their browsers through an SSH tunnel to the board's loopback
address. For a Windows-hosted trial, install WSL 2 with `wsl --install`, check the version
with `wsl -l -v`, and clone the repository inside the distro's Linux filesystem. Test the
actual service account after sign-in and after restart. It needs an unlocked Secret Service
session reachable by `secret-tool`, a working Claude connection and an `srt` sandbox
capable of starting a command. Having the binaries on PATH alone proves none of these.
See [Microsoft's WSL installation guide](https://learn.microsoft.com/en-us/windows/wsl/install)
and the [factory runner setup](development.md).

For WSL local mode, install the [local-mode prerequisites](../quickstart.md#local-mode)
and sign in to the coding CLI inside Ubuntu as the same user that runs Factory. Enable
Docker integration for that distro if using Docker Desktop. From the checkout in Ubuntu,
run `sh scripts/start.sh --local` and open its printed sign-in link in the Windows browser.
For a separate Linux host, run `ssh -N -L 4000:127.0.0.1:4000 user@host` from PowerShell
and use the board's sign-in link through the tunnel.

For pnpm projects, commit a root `pnpm-lock.yaml` and run `pnpm install --frozen-lockfile`
in `[agents].setup`. Leave the store path unset in the command. Factory puts downloads in
a temporary folder inside the clone and saves them in the ticket's local check cache,
even after a failed install. A retry on the same machine can reuse them. Another ticket,
a concurrent setup or a pruned cache may start cold. Installed packages are copied so
edits to `node_modules` cannot change cached files through hard links.

## Install private packages offline

Use the board's Linux account and pnpm 12. First configure the package scopes in
`pnpm-workspace.yaml` and authenticate pnpm using read-only, registry-scoped
credentials in the user's own `~/.npmrc`. Keep credentials out of the checkout.
Use a reviewed default-branch checkout. The preparatory fetch runs as your user,
outside the sandbox, with the checkout's lockfile and workspace configuration.
Never point it at agent changes or an unreviewed pull request.

From the Factory checkout, replace `frontend` with the registered repository name.
Use the same state directory as the board. This example uses the default for
`sh scripts/start.sh --local`.

```sh
.venv/bin/python scripts/seed_pnpm.py frontend ~/src/frontend \
  --state-dir "${XDG_STATE_HOME:-$HOME/.local/state}/code-factory-native"
```

The command prints the directory containing the packages and registry metadata.
Protect it like the private source code. The helper copies only the root
`pnpm-lock.yaml` and optional `pnpm-workspace.yaml` to an empty working directory.
It ignores pnpmfile hooks and disables lifecycle scripts during fetch. Repositories
requiring local patches, custom fetch hooks or registry mappings only in a project
`.npmrc` may need additional preparation.

In **Repositories**, edit the repository settings and add these keys under `[agents]`.

```toml
[agents]
setup = "pnpm install --offline --frozen-lockfile"
setup_timeout = 600
allowed_domains = []
```

The board copies the matching store and metadata into each setup sandbox, including
verification, and removes that copy before handing off the tree. Budget disk space for
a copy per concurrent setup. Run the helper on each worker machine whenever the reviewed
lockfile changes. A different repository or lockfile cannot reuse this seed. An unseeded
install with the settings above fails offline. Stop affected runs before removing old
seed directories or replacing a seed after a pnpm upgrade.

## Configure the repository

In repository settings, use the actual paths to the team's documents.

```toml
[agents]
project_edit_hooks = true
project_guidance = ["CLAUDE.md", ".claude/rules/ui-text.md", ".claude/skills/frontend/SKILL.md"]

[forge]
draft = true
branch_prefix = "factory"

[checks]
command = "pnpm lint && pnpm test:ui-text"
```

Replace the example check with the project's configured runner command that invokes both
existing checks. Run a deliberately failing fixture first and verify delivery waits for
the green result. Project guidance is Markdown from the tracked default branch at launch.
For automatic skill discovery, omit `project_guidance` from the example. Commit a
`.agents/skills/orders/SKILL.md` or `.claude/skills/orders/SKILL.md` file like this one.

```markdown
---
name: orders
description: Use when changing order forms or shipment validation.
---
Check the order form and shipment editor together. Run the validation tests for both.
```

Claude and Codex receive the skill path and up to 240 characters of description.
The agent decides which skills match and reads those bodies with `git show` at the
recorded revision. This requires shell access and the commit in the agent checkout.
Factory skips manual-only skills marked with `disable-model-invocation: true` or
`policy.allow_implicit_invocation: false` in the skill's `agents/openai.yaml`.
Factory ranks names and then descriptions by words shared with the ticket title
and labels. Stage matches break ties, followed by path order. Ranking considers
whole identifiers and camel-case parts, normalizes Unicode and reads descriptions
from the first 16 lines. If the bulk Git read exceeds its output
limit, ordering falls back to names and paths. Factory validates up to 64 candidates
and includes up to 16,000 bytes of entries. Identical descriptions share one
line with all matching paths. When an entry cannot fit, smaller entries can still
use the remaining bytes. A partial index is marked in the prompt.
Factory skips skills with malformed metadata or a front matter block or invocation
policy longer than 16,384 characters.

Keep the explicit list above to select only those files. It also supports `AGENTS.md`
and `.agents/skills/<name>/SKILL.md`. Root instructions and Claude rules require explicit
selection. Files that exceed the remaining 48,000-byte inline budget are referenced
by committed path. Use `project_guidance = []` to disable Factory's contribution.
The runtime's own discovery and permissions still apply.

For edit-time feedback, enable `project_edit_hooks` when the default branch
contains `PostToolUse` command hooks in `.claude/settings.json`. Factory
imports groups whose matcher is exactly `Edit`, `Write`, `Edit|Write` or `Write|Edit`.
Each command receives Claude's event JSON on stdin and runs in the ticket worktree with
the offline sandbox and a clean environment. Use `$CLAUDE_PROJECT_DIR` for project scripts.
A hook with `"async": true` runs in the background. A synchronous command can return exit code 2 and write a diagnostic to stderr for Claude. The default
timeout is 30 seconds and an explicit timeout can be 1 to 120 seconds. Unsupported options on
selected hooks stop launch with an error. Other project settings and hook events stay outside
this opt-in. Keep the delivery check for changes made by shell commands or other tools.
See [Claude's PostToolUse reference](https://code.claude.com/docs/en/hooks#posttooluse).

A new ticket such as FE-12 titled “Fix menu focus” gets `factory/FE-12-fix-menu-focus`.
Jira browse URLs and Linear issue URLs supply their issue key. Other sources use the Factory ticket ID. Set `[tickets] prefix` to choose its prefix.
## Start the ticket

In **Agents**, create an agent for Spec and Build. New agents have those two
columns selected. Assign Review separately for an independent reviewer. If the
board says agents are stopped, resume them before expecting work to start.

Register the checkout during first-run setup or use **Repositories** to clone the
repository from a configured Git provider. In **New ticket**, open **Repositories**
and select the frontend repository. Paste the complete issue URL in **Source**,
for example `https://example.atlassian.net/browse/DEMO-42`. A ticket titled
`Search` with the prefix above gets the branch `factory/DEMO-42-search`. A source
link provides the tracker key. Include the requirements and expected checks
in the ticket itself. Open a short link such as `/tickets/CF-1` to navigate to
the ticket in its repository.

## Verify the draft and promote it

For a test draft before the default branch merges, run
`sh scripts/promote-ticket.sh 123 test --before-merge` from a trusted checkout of the
tracked repository. Use a reviewed copy of this helper. It accepts an open same-repository
GitHub PR, applies its merge-base delta onto `test` and opens a draft from a separate
branch pinned to the source head and merge base. A change to either creates a new
preview. Close superseded drafts yourself. Skip the post-merge workflow for tickets
already promoted through this path to avoid duplicates.

Use a credential-free origin URL and authenticate through your Git credential helper.
On a retry the helper can reuse a matching open draft or finish opening one after a
successful push. It checks that the preview contains exactly one commit above the
target with the expected files and that any existing draft points to that revision.
If the branch changed, the target advanced or the draft was closed, inspect the prior
preview before proceeding. Always check the diff and CI on GitHub before merging.

The first draft targets the repository's detected default branch. Review it and mark it
ready using the forge. For GitHub, after merge, run `sh scripts/promote-ticket.sh 123 test`
from the tracked repository, substituting the merged PR number. Install the script from
Factory if running from another checkout. Use a merge commit for multi-commit tickets.
The script applies the merged delta to a clone of the target, opens a second draft and
leaves conflicts for review. To automate it, copy the [example workflow](examples/promote-ticket.yml)
to the pilot repository’s `.github/workflows/` and the script to its `scripts/` directory.
Enable Actions permission to create pull requests. If promotion PRs must trigger downstream
workflows automatically, use your approved GitHub App installation token for both checkout
and the CLI, and verify those checks appear on the promotion PR. The Git user needs
author identity and permission to push a branch and open a PR.

Select one UI ticket comparable to the team's baseline in scope and acceptance checks.
Record time from ready spec to first green draft, human questions and active minutes,
check failures, review corrections, cost, and time to the test PR. Verify both draft
states, branch names and changed files on the forge. Record host setup time separately.
One ticket can establish workflow fit; estimating a productivity change takes more runs.

The Windows WSL pilot workflow provisions a fresh Ubuntu distribution on a Windows runner.
It exercises a disposable credential round-trip, real Git promotion, launch integration tests
and a Windows PowerShell request to the running Factory board through localhost forwarding.
An authenticated model run and the team's hook commands still require the team's pilot environment.

## Check memory pressure in WSL

The disposable Windows runner caps WSL at 8 GiB using
[Microsoft's WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config).
It verifies the guest memory limit, starts the board and runs a cold install and production
build of Factory's frontend while checking board health. Its job log includes board resident
memory, peak resident memory, guest memory available, free swap and the change in kernel
OOM kills. The test uses native PostgreSQL and synthetic agents. A large monorepo, Docker
Desktop and a signed-in coding CLI can have a different footprint.

If the board exits on your workstation, capture the following inside Ubuntu before
restarting WSL. The kernel report identifies which process was killed. Compare the
`oom_kill` count before and after the run since it is cumulative.

```sh
free -h
awk '$1 == "oom_kill" {print}' /proc/vmstat
ps -eo pid,comm,rss --sort=-rss | head
journalctl -k -b --grep='Out of memory|Killed process'
```

Start with one agent slot and avoid running unrelated builds during the trial.
Record the install duration and the peak memory of the board and build processes
separately. An 8 GiB WSL limit applies to the guest as a whole.

## Diagnose registry access

From the Factory checkout in Ubuntu, run `.venv/bin/python scripts/probe_registries.py`
as the board user. It uses a temporary setup sandbox with three explicit HTTPS hosts,
without your project, npm credentials or package names. The Windows WSL pilot logs the
same diagnostic. A registry outage does not fail that workflow.

* `CONNECT=200` and a nonzero HTTPS status mean the tunnel and TLS worked. A 401 or
  405 at the registry root is a response, not proof that a specific package is accessible.
* A failed CONNECT points to the proxy or its upstream connection. Compare the same
  request from Ubuntu outside the sandbox with
  `curl -q -sSI --max-time 12 https://npm.pkg.github.com/ -o /dev/null -w '%{http_code}\n'`.
  If only the sandbox fails, record the host, status codes and srt version.
* For actual installation, `[agents].allowed_domains` replaces the default list.
  Include `registry.npmjs.org:443` and each registry or redirect host the project needs.
  Allowing a domain grants network access only. The sandbox does not import your home
  `.npmrc` or shell tokens. Never put credentials in setup commands or tracked files.

## Run a UI-text guard before Claude commits

Set `project_commit_hooks = true` under `[agents]` separately from edit hooks.
Commit the guard on the trusted default branch in `.claude/settings.json`.
For example, a project with a `test:ui-text` script can use this configuration.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "if": "Bash(git commit *)",
            "command": "pnpm test:ui-text",
            "timeout": 60
          }
        ]
      }
    ]
  }
}
```

Factory selects synchronous command hooks with the exact Bash matcher. With no
`if` filter, it adds `Bash(git commit *)`. Explicit filters may also use
`Bash(git commit:*)` or `Bash(git commit)`. Unsupported conditions and async
guards stop launch. Use a Claude Code version that supports
[hook conditions](https://code.claude.com/docs/en/hooks).

The guard runs offline in the same sandbox as edit hooks. It receives the tool
event on stdin. A nonzero exit or structured refusal blocks the call and sends
feedback to Claude. Successful output cannot grant permissions or replace the
command. Keep stdout below 64 KiB and send actionable failures to stderr.
Check this by staging a known violation and requesting a commit. Keep a required
delivery check too, since other runtimes, aliases and indirect Git invocations
can commit without a matching Claude Bash event.

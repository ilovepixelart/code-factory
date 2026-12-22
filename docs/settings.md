# Settings

## Repositories and Git providers

Open **Git providers** and select **Add provider** in the upper right. Choose GitHub,
GitLab or Azure DevOps (VSTS) and enter the GitHub organization or username, GitLab
group path or Azure organization. For private repositories, paste an existing personal
access token with repository read access. Azure requires a token even for public access.
Select **Verify and save**. Factory checks the repository listing before saving.

Use **Check connection** for a fresh read of that account's catalog. Factory
compares saved links with the returned repositories, including any temporarily
untracked links. The counts and check time are held in this browser
temporarily. Listing a repository cannot confirm clone or write access.
Select the **linked repositories** count to see which managed clones are tracked
on this Factory. A local checkout remains separate, even when its name matches
a previously managed repository.

The token lives on the machine running Factory. The database holds a reference to it.
On macOS, Factory uses Keychain. On Linux, including [WSL 2](guides/frontend-team-pilot.md),
the Factory account needs `secret-tool` and an unlocked Secret Service keyring.
Check the keyring after restarting the host. If it is unavailable, saving a token fails.
A browser on Windows uses the Factory host's store.

Select **Edit** beside an account. If it has no linked repositories, you can correct
the account name or choose another Git service. Leave the token blank to keep the
same service's saved token or public access. To switch services on a token-backed
connection, supply a new token for the destination. Factory never forwards a saved
token between services. **Cancel** discards the draft.

For a linked provider, **Edit** lets you add or replace a token. Factory checks that
the new token can list every linked repository. Listing a repository does not prove
push or merge access. Saved repository settings still count as links when a checkout
is temporarily untracked. Choose **Add provider** for another account.

A conflicting edit requires reopening the dialog. If a save could not be confirmed,
reload the list before retrying. Check the host credential store if cleanup could
not be confirmed. Revoke a previous token with its issuer only after checking it is
no longer needed. Saving a token in Factory does not create provider grants or
configure review and merge credentials.

In **Repositories**, select **Add repository** in the upper right. Choose a configured
Git provider, then open **Repository** to browse or search its catalog. You can search
by repository name or path, including a GitLab subgroup or Azure project. Select one
repository and check its **Clone URL**. Only **Clone and add** starts a clone.
Factory rechecks the selection and clones it under the private `projects` folder in
its state directory.
The canonical HTTPS link identifies the remote. The checkout keeps the repository's
short name for compatibility with existing ticket addresses. A conflicting name is
refused. Retrying the same selection preserves a registered checkout. Untracking a
checkout does not delete it. Each ticket run still gets its own isolated Git tree.

Choose **Inspect** on a repository to see readiness details. Choose **Settings** to
edit and save its configuration for this Factory. A failed save keeps the draft open.
**Reload saved settings** replaces the draft with the current saved version.
A managed clone starts with database defaults. The migration registers existing
paths without reading files. Legacy repositories use their local configuration until
the first save imports it. The editor retains the original file. Empty saved text
means defaults. For trusted repositories, **Allow TOML overrides** lets
`.code-factory/config.toml` in the main checkout replace individual keys, including
commands and permissions. Lists and map-valued keys replace the entire value.
Disabling overrides restores the saved baseline. An invalid override blocks reads
until corrected or disabled. Updates apply on the next settings read, without restarting
Factory. Already launched processes keep their original arguments.

In **New ticket**, open **Repositories** to select one or more registered repositories.
Review the primary repository and optional instructions. A group creates one linked ticket per repository in
one transaction. Each has its own checkout, scope, budget and delivery settings. Select
**Primary first** to wait for the primary's verified review before automatic dispatch.

## Other settings

The `settings` module also reads a repository's `.code-factory/exceptions.toml`,
`templates/*.md` and `agents/<stage>.md`. The `intake_key_grants` table records which repository
and address a tracker key may serve. The `board_settings` table holds two board-wide settings.

- `agent_slots` caps concurrent agent runs across repositories.
- `prune_days` supplies the default retention period for check history and session spools.
  An explicit day count overrides it. A prune requires one of these values and only removes data
  when called with `apply=True`.

The keys and what each takes are in [reference/config.md](reference/config.md), generated from the
models in `settings/models/config.py`. The commands are in
[reference/commands.md](reference/commands.md). The module map, the [feature
map](reference/feature-map.md) and the [database tables](reference/database-tables.md) come from
`app.MODULES` and the tables on `platform.db.Base`. Every page is rewritten by `code-factory docs
--out docs/reference` and a test fails when a committed copy differs from what the code produces. A
module that adds a command, a route or a table changes these pages: regenerate them after merging.

## Two readings of one file

| | `load` | `check_config` |
|---|---|---|
| Invalid key | dropped, the rest read | reported as `path:line: message` |
| Unknown table or key | ignored | reported |
| Automation or scorer entry with any key off | skipped whole | reported |
| Unreadable, non-table or syntactically broken file | an empty config | reported |
| Raises | never | never |

Both come from the same findings (`settings/rules/config.py`), so they cannot disagree about what
is wrong. A key reads `None` when unset: the default of a key belongs to the module that acts on it.
Only `tickets.prefix` (`CF`) is defaulted here.

## Rules worth knowing

- The configuration is read from a repository's main checkout only. A branch that edits
  `config.toml` takes effect when it merges: `config show` reads the main checkout of the
  repository holding PATH, while `config check` validates the tree it is run in.
- `load` reads up to 256 KiB once per call and caches the parse by exact contents for 64 roots.
  Same-size rewrites take effect even if the file timestamp stays the same. The returned object is
  shared.
- A checks container mount is held away from the secret folders under `~/` read as a synthetic
  `/home` and as the real home folder, so an absolute spelling of either is refused too. Mounts
  compare by the folder they reach: `//` is folded and links are followed only below the real home
  folder and the repository (never into the synthetic `/home` elsewhere, which can be an automount
  map: a link there is refused before it is touched, and an explicit host in `/home` outside the
  real home is refused), by `lstat` and `readlink` one component at a time (a component or link
  target on `/net`, `/Volumes`, `/mnt` or `/Network` is refused before it is touched; so is a host
  path that starts there, or holds a control character). A resolution gets 2 s and one of 4
  process-wide workers; one that fails, loops, times out or finds no worker counts as reaching a
  secret. Each path resolves once per scan, and a scan has a 6 s deadline: past it `check_config`
  reports one problem naming `config.toml` and the mounts it could not judge, and `load` raises
  `ConfigUnjudgedError` with the same sentence instead of returning an empty config; so does a
  `stat` or read of the file that times out (5 s), since it may hold mounts. A config with mounts is
  re-judged on every load.
- Files are read below the root with no link followed (every folder and the file open with
  `O_NOFOLLOW`), at most 256 KiB for config and exceptions and 64 KiB for a template, valid UTF-8
  or the file reads as missing. A file that is present but cannot be read is a problem in a check,
  never a silent skip. A lockfile is read up to 2 MiB (pnpm) or 8 MiB (Cargo).
- `check_exceptions` needs facts from the tickets module (does a ticket exist, which tickets share a
  branch). That module calls `SettingsService.bind_ticket_facts` from its `provide`; until it does,
  the report says `ticket references` are unchecked instead of passing them.
- An expired exception fails on main's own tree and on a branch whose tree (committed or not)
  differs from the fork point in an exception, an ignore or a locked version; on any other branch
  it is a note. The fork point is `origin/HEAD`,
  then `main`, then `master`.
- `review_guide(root)` is `.code-factory/REVIEW.md` as the base branch commits it (the first of
  `origin/HEAD`, `main`, `master` that holds a commit, as branches, never tags), stripped, with the
  ref it came from; a guide edited on a ticket's branch or not committed is not read, and an empty
  one is None.
- `board_settings()` reads and `set_board_setting(key, value)` writes the board-wide numbers; None
  clears a key, 0 is a value, and an unset key reads None. Column limits belong to the tickets
  module.
- A tracker key may go only to its tracker's own host or this machine (`tracker_allowed`), is named
  only under `CODE_FACTORY_INTAKE_`, and serves only the repository and address its grant names.
  The check compares the repository as text, as the caller passes it.
- GitHub issue intake reads one page of up to 100 open issues per repository per poll, oldest
  first. It saves the next cursor after processing the page and resumes from it after restart.
  At the end it starts a fresh sweep so reopened issues and permission changes are picked up.
  Changing the origin or required label selects a separate checkpoint. Up to four repositories
  poll concurrently. An issue is filed only once per source and only for an author
  with write, maintain or admin access. Factory skips logins ending in `[bot]`.
  You can also require a label.
- `[intake]` takes tickets from Linear, Jira and Slack besides GitHub issues
  (`delivery/adapters/trackers.py`), each read only with a key this machine granted to that
  repository at that address (`code-factory secret set <name> --repository --url`), the key the
  `*_token_env` field names, from the credential store, else the environment. Linear: open issues
  (state type not completed, canceled or duplicate) with `linear_label`, and only the key's own with
  `linear_assigned`. Jira: the issues of `jira_jql` whose status category is not done, page after
  page across polls; Jira refuses a JQL with no search restriction. For Slack, each poll requests
  one page of up to 100 recent messages from `slack_channel`. Only messages with text and
  the configured `slack_reaction` are eligible. Each ticket links to the message permalink.
  Reactions on messages outside that page can be missed. A Bug type or label files
  a bug, anything else a feature; Linear's priority 1 to 4 and Jira's Highest to Lowest (or Blocker
  to Trivial) become urgent to low, a due date carries over, a Jira description is converted to
  markdown. Factory remembers tracker parent and blocking links even when the issues arrive in
  different polls. A child waits for unresolved blockers to be imported, then for their tickets to
  merge. A parent link alone does not hold an agent. A completed import keeps its source receipt if
  the tracker stops listing it, and reconciled links respect later owner edits.

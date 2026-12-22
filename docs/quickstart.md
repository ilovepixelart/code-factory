# Running code-factory

Choose [Local mode](#local-mode) to use Claude Code or Codex installed on your machine.
Choose [Server mode](#server-mode) to run the board and database in Docker.

On Windows, use a WSL 2 distribution or connect your browser to a Linux-hosted board.
The [Windows frontend pilot guide](guides/frontend-team-pilot.md) covers the checkout,
credentials, sandbox and Windows-to-board connection.

## Get the source

With Git installed, run these commands in your terminal. On Windows, use the terminal inside
your WSL distribution.

```sh
git clone https://github.com/ilovepixelart/code-factory.git
cd code-factory
```

Run the launcher commands from this directory. The repository you want agents to work on can
live in a separate checkout. For a shared team installation, follow the
[shared database setup](guides/shared-database.md) before starting the boards.

## Server mode

With the Docker Compose plugin available and the source checked out, run:

```sh
sh scripts/compose.sh
```

Open the printed one-time sign-in link in your browser. The script creates a database password,
starts PostgreSQL, applies migrations, and waits for the board. Docker builds the image on the first
run. If you have a prebuilt compatible image, set `CODE_FACTORY_IMAGE` to its name before launching.
Use `CODE_FACTORY_COMPOSE_PORT=4010` if port 4000 is in use. PostgreSQL and the board state are
stored in named volumes. Docker restarts the board and PostgreSQL automatically after a process exits. For unattended
server operation, use a host that stays awake and starts Docker on boot.
`docker compose stop` stops the stack and retains the data. Run the script again for a fresh sign-in
link. After updating the source, use `docker compose build factory` to rebuild the app image.

Clone a Git repository into the stack's repository volume, then track it:

```sh
docker compose exec factory git clone <repository-url> /repositories/my-repo
docker compose exec factory code-factory-container track /repositories/my-repo
```

Server mode binds the board to loopback and keeps its own repository volume. Use
[Local mode](#local-mode) for live runs with the coding tools installed on your machine.

## Local mode

Install and start Docker with Compose. Install [uv](https://docs.astral.sh/uv/) 0.13.9 or newer,
Node 26 or newer, and pnpm 12.14. Install and sign in to Claude Code or Codex. Codex also needs the
`srt` sandbox executable on your PATH. See [Agents](agents.md#using-an-installed-coding-cli).

From the source checkout, run:

```sh
sh scripts/start.sh --local
```

This installs the locked dependencies, builds the web app, and starts a dedicated PostgreSQL
container bound to a free loopback port. It generates the database password, applies migrations,
and opens the board signed in. The first run downloads dependencies and may pull PostgreSQL.
The database keeps its data in a Docker volume between launches. In Docker Desktop, the
`code-factory` project contains `postgres` and its one-time `postgres-init` container.
Server mode uses the separate `code-factory-docker` project. The default board port is 4000.
If another app needs that port, run `CODE_FACTORY_PORT=0 sh scripts/start.sh --local` to choose
a free port and print its sign-in link.

Open **Git providers** to connect an account. In **Repositories**, select that provider and a
repository, then choose **Clone and add**. For a checkout already on this machine,
choose **Use an existing local checkout** on the first-run board instead.
Then open **Agents → Local harnesses** to set up a coding agent.

Ctrl+C stops the board. To stop its database and keep the data, run:

```sh
docker compose -f compose.yaml -f compose.native.yaml stop db
```

## Bring your own database

Use a source checkout on macOS, [uv](https://docs.astral.sh/uv/) 0.13.9 or newer (it installs
Python 3.14), Docker for PostgreSQL, and Node 26 or newer with pnpm 12.14 to build the web app.
The documented setup uses the macOS keychain for database credentials. The board serves one
owner on the local machine.

### Set up once

1. Store a generated password for the database role in the keychain, then start PostgreSQL 18 with a
   `code_factory` role and database, and a database for the tests:

   ```sh
   security add-generic-password -a code_factory -s code-factory-postgres -w "$(openssl rand -hex 24)"
   docker run -d --name code-factory-dev-postgres -p 127.0.0.1:5432:5432 \
     -v code-factory-dev-pg18:/var/lib/postgresql \
     -e POSTGRES_USER=code_factory -e POSTGRES_DB=code_factory \
     -e POSTGRES_PASSWORD="$(security find-generic-password -a code_factory -s code-factory-postgres -w)" \
     postgres:18-bookworm
   for _ in $(seq 30); do docker exec code-factory-dev-postgres pg_isready -q -h 127.0.0.1 -U code_factory && break; sleep 1; done
   docker exec code-factory-dev-postgres createdb -U code_factory code_factory_test
   ```

2. Put the settings in `.env.local`, which git ignores and only you may read:

   ```sh
   install -m 600 /dev/null .env.local
   cat > .env.local <<EOF
   CODE_FACTORY_DATABASE_URL=postgresql+asyncpg://code_factory:$(security find-generic-password -a code_factory -s code-factory-postgres -w)@127.0.0.1:5432/code_factory
   CODE_FACTORY_PORT=4000
   EOF
   ```

   A URL without the password (`postgresql+asyncpg://code_factory@127.0.0.1:5432/code_factory`)
   works too: the password is then read from the keychain item `code-factory-postgres`.

3. Install, migrate and build the web app:

   ```sh
   uv sync --locked
   uv run code-factory db upgrade
   pnpm --dir web install --frozen-lockfile && pnpm --dir web build
   ```

### Run

```sh
sh scripts/start.sh
```

The script syncs the dependencies, installs and builds the web app, runs `code-factory db check`
(it never migrates; see [Upgrade](#upgrade)), then `code-factory serve` with the script's
arguments. Once built, `uv run code-factory serve` alone starts the same board.

It serves on `CODE_FACTORY_PORT` (4000) and opens the default browser signed in; it opens nothing
when stdout is not a terminal, with `--no-open` or with `CODE_FACTORY_OPEN=false`. Against a running
board, `uv run code-factory open` signs the browser in again and `uv run code-factory sign-in`
prints a one-time link (valid for 60 seconds). `curl http://127.0.0.1:4000/api/ready` checks it.

The web app on its own, with hot reload:

```sh
pnpm --dir web dev      # Vite on http://localhost:5173, /api proxied to 127.0.0.1:4000
```

## MCP clients

An HTTP client connects to `http://127.0.0.1:4000/mcp/` with `Authorization: Bearer <token>`; make
the token with `uv run code-factory token create --label <machine>` in a shell configured for the
board's database. In Server mode, use
`docker compose exec factory code-factory-container token create --label <machine>`.
A stdio client runs
`uv run code-factory mcp` with `CODE_FACTORY_DATABASE_URL` and `CODE_FACTORY_MCP_TOKEN` set. Runs
get tokens of their own; see [api.md](api.md).

### Read Jira and Confluence through MCP

On the Factory host, open **Agents → MCP → Connect Jira**. Approve access
in Atlassian and select a site if prompted. This connects both Jira and
Confluence. See [MCP connections](mcp-connectors.md) for setup, permissions,
custom servers and troubleshooting.

Open **Agents → MCP** (`/agents?tab=mcp`) to see the configured site, credential
status and repository access. **Test connection** lists the two supported read
tools that Atlassian advertises. Paste a Jira issue or Confluence page URL into
**Document preview** to check access as the board owner. Preview text is limited
to 12,000 characters. The last five checks and their durations disappear when
you leave the tab.

Factory connects to [Atlassian MCP](https://support.atlassian.com/atlassian-ai-gateway/docs/configure-authentication-via-api-token)
over Streamable HTTP. This works independently of Jira issue intake. Reading a
link does not create a ticket, post a comment or change the external document.

**Manual API token setup** is available for hosts without interactive sign-in.

1. Enable API token access for Atlassian MCP in your organization. Use an account
   with read access only to the projects and spaces you want to share.
2. In **Agents → MCP**, enter your **Jira site URL** and choose **Save site**.
   Factory stores the hostname in PostgreSQL for this profile. For a personal
   API token, set `CODE_FACTORY_ATLASSIAN_EMAIL=you@example.org` in the board's
   `.env.local` using your email. Leave it unset for a service account bearer token.
3. Run `uv run code-factory secret set ATLASSIAN_MCP_TOKEN` on the Factory host.
   Enter the token at the prompt. Restart the board or stdio server.
4. As an owner, call `get_atlassian_document` with one of these example inputs
   after replacing the site, key and page ID.

```json
{"url":"https://acme.atlassian.net/browse/ENG-42"}
```

```json
{"url":"https://acme.atlassian.net/wiki/spaces/ENG/pages/12345/Requirements"}
```

By default only owners can fetch content. To let runs and coordinators read
links in a trusted repository, set `CODE_FACTORY_ATLASSIAN_REPOSITORY=my-repo`
before starting Factory. A link must appear in the ticket source or description.
Runs use their own ticket. Coordinators must pass `ticket_id`. Anyone who can
supply those links may cause the agent to read content accessible to the service
account, so limit that account's permissions accordingly.

The response includes the document kind, key, text and a truncation flag.
Factory returns at most 12,000 characters. Treat content as external data.
Remove access with `uv run code-factory secret remove ATLASSIAN_MCP_TOKEN` and
unset any corresponding environment credential.

## Track a repository

Open **Git providers** to add an account. Choose **Add repository** beside the
account to open its repository picker. You can also start in **Repositories**
and select the provider there. Select a repository, then choose **Clone and add**.
Factory manages the local clone and highlights the repository in the readiness list.

For an existing checkout, choose **Use an existing local checkout** during first-run setup.
For Server mode, see the
[container checkout steps](#server-mode). From a shell configured for the board's database:

```sh
uv run code-factory track ~/code/my-repo
```

Choose **New ticket** on a repository to start with it selected. You can add
more repositories in the same form. Save settings under
**Repositories**. Existing local checkouts keep using their file until the first save.
See [database settings and optional TOML overrides](settings.md#repositories-and-git-providers),
the [configuration reference](reference/config.md) and
[worktree setup guide](guides/operations.md#agent-worktree-setup).

Use the **repository picker** at the top of the sidebar to filter Tickets and Memory.
The browser remembers your choice and uses it as the default for new tickets.
Choose **All repositories** to clear it. Analytics still covers all tracked repositories.

Factory can push a branch and open a review on GitHub.com, GitLab.com or Azure Repos.
Set `ship = false` under `[agents]` to keep shipping manual while you try Factory.
Merging requires owner approval by default. Complete Azure pull requests in Azure Repos.
See [Git providers](guides/git-providers.md) for credentials and validation status.

## Run the first agent

Set up [Claude Code or Codex](agents.md#using-an-installed-coding-cli) with an existing
login or a [local model server](agents.md#connect-a-local-model-server). Assign an agent
to Spec and Build, and a different agent to Review. Open **Repositories** and save the following
settings for the repository you want to try. For a
Python project that can run pytest on the host:

```toml
[agents]
review = true
ship = false

[checks]
command = "python3 -m pytest -q"
```

For an npm project with a committed `package-lock.json`, install dependencies when Factory creates
the worktree. Checks run without network access. Keep the install command out of the check itself:

```toml
[agents]
review = true
ship = false
setup = "npm ci --no-audit --no-fund"

[checks]
command = "npm test"
```

Commit this configuration before filing the first ticket. Setup runs when a worktree is created.
Use your repository's existing test command in place of `npm test` if it differs.

Choose a small change you can verify yourself. For example, in a repository with a CSV export,
a first ticket could say “Keep the header row when exporting zero records. Preserve the existing
output for nonempty exports. Add tests for both cases.” The agent can work from the behavior,
and the reviewer can check whether the change meets it.

File the ticket and set its test pattern if the repository puts tests outside `tests/`.
The scheduler starts eligible work and hands completed Spec work to Build. Answer open
questions in Inbox and check the card's queue reason if work pauses. A manually pinned
stage stays in place until you move it.

With `ship = false`, a local ticket branch enters Review when its current commit passes
the required ticket check. A fast check alone is insufficient. A new commit needs its own
passing check. You can inspect the branch and stop there without pushing or opening a PR.
For automatic pull requests, use a GitHub remote, sign in with `gh`, and enable `ship`
on that repository. The board waits for owner merge approval by default.

See the [host checks example](../.code-factory/config.example.toml) for the fast and full
commands used by this project. For a network-disabled checks container, see the
[runner setup](guides/development.md). To explore the UI without using model quota, use
the [sample board](#sample-boards).

## Upgrade

The Local and Server mode launchers migrate their managed databases. With your own database,
`code-factory serve` refuses to start when the schema is behind. Back it up before running the
upgrade (`pg_dump` comes with `brew install libpq` on macOS):

```sh
mkdir -p ~/.local/state/code-factory/backups
PGPASSWORD="$(security find-generic-password -a code_factory -s code-factory-postgres -w)" \
  pg_dump -h 127.0.0.1 -U code_factory -d code_factory -Fc \
  -f ~/.local/state/code-factory/backups/code_factory-$(date +%F).dump
uv run code-factory db upgrade
uv run code-factory db check      # "database is at head"
```

`pg_restore -h 127.0.0.1 -U code_factory -d code_factory --clean <file>` puts a backup back.

## Sample boards

### Explore the board with Docker

[Get the source](#get-the-source) and start Docker with Compose v2 or later. In a shell
with curl on macOS, Linux or WSL 2, run the command below. The first build downloads
dependencies and can take several minutes.

```sh
sh scripts/try-demo.sh
```

Open the printed sign-in link in a private browser window. Keep that link out of screenshots
and shared logs. The demo uses port 4321 on loopback. If it is busy, start with
`CODE_FACTORY_DEMO_PORT=4322 sh scripts/try-demo.sh`.

1. Open **Tickets** and find **Gift cards** in Spec. Read the questions on the ticket.
2. Open **Inbox** and choose an expiry policy. The sample records your answer.
3. In **Sessions**, inspect the search ranking work to see the tools a run used.
4. In **Analytics**, choose the last 30 days. The numbers illustrate the fictional history.

The demo runs a private PostgreSQL instance inside Docker and mounts no host repositories,
credentials or database volumes. Agents start stopped. Recorded runs and pull requests
are examples. Live delivery requires a configured board. You may see deferred GitHub
operations in the container logs because the demo has no GitHub CLI or credentials.

Stop the demo with `sh scripts/try-demo.sh stop`. Stopping or starting it again discards
demo changes. The Docker build cache stays available for the next launch.

### Developer demo on macOS

To look at the web app and polish a page, use the demo board: a board in use, with data on every
page, served on its own port.

From a fresh macOS checkout, complete steps 1 through 3 of [Bring your own database](#set-up-once)
first. The demo launcher expects PostgreSQL on loopback port 5432, the `code_factory` role,
its Keychain password, and a database named `code_factory_test`. You can explore the sample
without signing in to a coding agent. Each launch replaces the previous demo data.

```sh
sh scripts/demo.sh                    # http://127.0.0.1:4321, opens the browser signed in
```

It rebuilds the schema `demo` of `code_factory_test` on every start and loads the `demo` sample into
it through each module's own service: three git repositories with a dated history under
`~/.local/state/code-factory-demo` (`CODE_FACTORY_DEMO_STATE`), 26 tickets across the columns,
documents, questions, memory entries and proposals, Claude Code and Codex agents, claims, reviews,
check runs, a repair round, sessions timed as measured agent runs were, benchmarks, releases and a
capture. The board includes saved views and a Build limit. Inbox
shows ready, failing and idle pull requests, a rule to adopt from answered permission requests and,
while the demo is served, one permission request waiting on the repair run (a request is withdrawn
when its waiter ends, so `sample/service/permissions.py` holds it from the serving process, and only
on a sample's schema of a `_test` database). Factory uses recorded run costs, pull request outcomes
and review-role notes. Flow includes question waits and gate timing budgets. Agents are held, so the
demo never starts a run. It never touches the `code_factory` database or a board on another port.
Benchmarks compares two build setups and a review setup; Self-improvement lists the pull request
linked to a scorer failure.
`web/tests/e2e/demo_pages.spec.ts` visits each visible page over the sample.

The browser tests load the smaller `board` sample (`sample-load board`) into a schema of their
own; the same commands load either by hand:

```sh
export CODE_FACTORY_DATABASE_URL=postgresql+asyncpg://code_factory@127.0.0.1:5432/code_factory_test
export CODE_FACTORY_DB_SCHEMA=demo
uv run code-factory sample-prepare
uv run code-factory sample-load board
CODE_FACTORY_PORT=4321 uv run code-factory serve
uv run code-factory sample-drop       # when done
```

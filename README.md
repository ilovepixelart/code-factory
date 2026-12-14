# Code Factory

[![Code Factory. From coding agents to a software factory.](docs/assets/code-factory.png)](https://ilovepixelart.github.io/code-factory/)

[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https://raw.githubusercontent.com/ilovepixelart/code-factory/main/pyproject.toml)](https://github.com/ilovepixelart/code-factory/blob/main/pyproject.toml)
[![License](https://img.shields.io/github/license/ilovepixelart/code-factory)](https://github.com/ilovepixelart/code-factory/blob/main/LICENSE)
\
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=coverage)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
\
[![Reliability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)

**Code Factory is a self-hosted delivery board for Claude Code and Codex.** Follow tickets
across repositories, see what each agent changed and review pull requests in one Inbox.
Merges need your approval by default.

[Try the demo](#try-the-demo) · [Get started](#get-started) · [Features](#features) · [Documentation](#documentation) · [Website](https://ilovepixelart.github.io/code-factory/)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/web/static/board-dark.png">
  <img src="site/web/static/board.png" alt="Sample board with gift card tickets in Spec, Build and Review, alongside merged work from other repositories.">
</picture>

## Try the demo

Explore a populated board with **no model account or GitHub token**. You’ll need Git, curl and
Docker with Compose v2 on macOS, Linux or WSL 2.

```sh
git clone https://github.com/ilovepixelart/code-factory.git
cd code-factory
sh scripts/try-demo.sh
```

Open the private sign-in link printed in your terminal. Find **Gift cards** in **Tickets**, then
open **Inbox** to decide whether gift cards expire. The demo uses a temporary database.

Stop it with `sh scripts/try-demo.sh stop`. [Full demo walkthrough](docs/quickstart.md#sample-boards)

## Get started

Choose one mode and run its command from the repository root. Both use Docker Compose.
Reuse your demo checkout or [clone the source](https://github.com/ilovepixelart/code-factory/blob/main/docs/quickstart.md#get-the-source).

### Local mode

Use your signed-in Claude Code or Codex CLI. Check the [local prerequisites](docs/quickstart.md#local-mode) first.

```sh
sh scripts/start.sh --local
```

The board opens signed in. PostgreSQL runs in Docker.

### Server mode

Run the board and PostgreSQL together in Docker. Open the one-time sign-in link printed in your terminal.

```sh
sh scripts/compose.sh
```

### Your first ticket

[Track a repository](docs/quickstart.md#track-a-repository), configure
[its checks](docs/checks.md) and [start an agent](docs/quickstart.md#run-the-first-agent).

Each board serves one owner on loopback. Teams can [share tickets and delivery history](docs/guides/shared-database.md)
through PostgreSQL while running agents on their own machines.

## Features

- **Automatic repairs.** A confirmed CI failure or merge conflict can send a ticket back to an
  agent. The default limit is [three repair rounds per ticket](docs/agents.md#automatic-repairs).
- **Shared memory.** Approve a lesson from a Claude Code session so Codex can use it on the
  next ticket. You decide which [rules and decisions](docs/store.md) agents keep.
- **Multiple repositories.** Group tickets by repository, save filtered views and spot blocked
  work across projects on [one board](docs/board.md).
- **Run history.** Revisit the log for each attempt, inspect the [session timeline](docs/sessions.md)
  and track [delivery time and cost](docs/factory.md).

## How a ticket moves

| Stage | What happens |
| --- | --- |
| **Spec** | Define the expected behavior and acceptance checks. Answer questions in the Inbox. |
| **Build** | An agent works in an isolated Git checkout. The board records checks against the commit. |
| **Review** | Inspect the diff and findings. A reviewer can send the ticket back to Build. |
| **Merged** | Code Factory checks the latest commit and applies your [merge rules](docs/delivery.md#merging). |
| **Released** | Publish [release notes](docs/releases.md) to archive the included tickets. |

If a ticket sits in Build with no agent running, open it to see the queue reason,
last run and check output. [How stages work](docs/stages.md)

<details>
<summary>See the handoffs between the owner, agent and GitHub</summary>

```mermaid
sequenceDiagram
    autonumber
    actor Owner
    participant Board
    participant Agent as Claude Code or Codex
    participant Checks
    participant GitHub

    Owner->>Board: File a ticket in Spec
    Board->>Agent: Start a run in the ticket's own checkout
    Agent->>Board: Record requirements, notes and commits through MCP
    opt A decision needs the owner
        Agent->>Board: Ask a question or request a permission
        Owner->>Board: Answer in the Inbox
    end
    Board->>GitHub: Push the branch and open the pull request
    Board->>Checks: Run the repository's checks on the commit
    Board->>Agent: Start a review run
    Agent->>Board: Pass, or send findings back to Build
    Board->>GitHub: Merge when the checks, review and policy allow
```

</details>

## Documentation

| Task | Guides |
| --- | --- |
| Set up a board | [Quickstart](docs/quickstart.md) · [Shared database](docs/guides/shared-database.md) · [Upgrades](docs/quickstart.md#upgrade) |
| Run agents | [Agents and harnesses](docs/agents.md) · [Queue](docs/follower.md) · [Runs](docs/runs.md) · [Sessions](docs/sessions.md) |
| Ship changes | [Checks](docs/checks.md) · [Delivery](docs/delivery.md) · [Releases](docs/releases.md) · [Analytics](docs/factory.md) |
| Connect tools | [CLI commands](docs/reference/commands.md) · [MCP setup](docs/quickstart.md#mcp-clients) · [HTTP API](docs/api.md) |
| Operate the service | [Configuration](#configuration) · [Troubleshooting](docs/guides/operations.md) · [Feature map](docs/reference/feature-map.md) |
| Contribute | [Development](#development) · [Architecture](docs/architecture.md) · [Diagrams](docs/diagrams/) · [Tech stack](#tech-stack) |

## Configuration

| Scope | Where it lives | Reference |
| --- | --- | --- |
| The app | `CODE_FACTORY_*` variables in the environment or `.env.local` | [Environment settings](docs/reference/environment.md) |
| A tracked repository | `.code-factory/config.toml` in that repository | [Repository TOML](docs/reference/config.md) |

### Connect a client

| What | Where |
| --- | --- |
| The board | <http://127.0.0.1:4000> |
| Swagger UI | <http://127.0.0.1:4000/api/docs> |
| MCP over HTTP | `http://127.0.0.1:4000/mcp/` with `Authorization: Bearer <token>` |
| MCP over stdio | `uv run code-factory mcp` |

## Development

Read the [contributing guide](CONTRIBUTING.md) and [testing guide](docs/testing.md).
Run the [development gate](docs/guides/development.md) before committing.

```sh
sh scripts/gate.sh
```

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.14, async throughout |
| HTTP and MCP | FastAPI, FastMCP (streamable HTTP and stdio), uvicorn |
| Data | PostgreSQL, SQLAlchemy asyncio with asyncpg, Alembic |
| Web app | Vue 3, Vue Router, Vite, Tailwind CSS, shadcn-vue on Reka UI, TypeScript |
| Tooling | uv, ruff, ty, import-linter, pytest with xdist, vitest, Playwright |

## License

Code Factory is licensed under the [MIT License](LICENSE). See the
[third-party notices](THIRD_PARTY_NOTICES.md) for bundled assets.

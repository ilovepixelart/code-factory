# Code Factory

[![Code Factory — From coding agents to a software factory.](docs/assets/code-factory.png)](https://ilovepixelart.github.io/code-factory/)

[![Release including prereleases](https://img.shields.io/github/v/release/ilovepixelart/code-factory?include_prereleases&color=ef895e)](https://github.com/ilovepixelart/code-factory/releases)
[![License](https://img.shields.io/github/license/ilovepixelart/code-factory)](https://github.com/ilovepixelart/code-factory/blob/main/LICENSE)
[![Verify](https://github.com/ilovepixelart/code-factory/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/ilovepixelart/code-factory/actions/workflows/verify.yml)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=coverage)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)

**Code Factory is a self-hosted delivery board for Claude Code and Codex.** Run agents across
repositories, follow repairs and review pull requests from one Inbox. Each ticket gets an
isolated Git checkout. Merges need your approval by default.

[Get started](#get-started) · [Try the demo](#try-the-demo) · [Documentation](#documentation) · [Project site](https://ilovepixelart.github.io/code-factory/)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="site/web/static/board-dark.png">
  <img src="site/web/static/board.png" alt="Sample board with gift card tickets in Spec, Build and Review, alongside merged work from other repositories.">
</picture>

## Features

- **Automatic repair loops.** A confirmed CI failure or merge conflict can send a ticket back to an
  agent. The default limit is three repair rounds per ticket. The board shows when you need to step in.
- **Shared memory.** Agents propose lessons and decisions. You approve what future sessions can
  load, so a rule learned by Claude Code is available to Codex too.
- **One board across repositories.** See active work and blocked tickets together, group cards by
  repository or save a filtered view for one project.

Each attempt keeps its own log. Inspect the [session timeline](docs/sessions.md), review
[check results](docs/checks.md) for a specific commit and track
[delivery time and cost](docs/factory.md). The [feature map](docs/reference/feature-map.md)
lists all modules, commands, MCP tools and routes.

## How a ticket moves

| Stage | What happens |
|---|---|
| **Spec** | Define the expected behavior and acceptance checks. Answer the agent’s questions in the Inbox. |
| **Build** | An eligible agent claims the ticket when dependencies and capacity allow. The board records the change and its checks. |
| **Review** | Inspect the diff and review findings. A reviewer can send the ticket back to Build. |
| **Merged** | Code Factory checks the current pull request head and applies your repository’s merge rules. |
| **Released** | Publish release notes to archive the tickets included in the release. |

A ticket in Build can be waiting for an agent. Open it to see the queue reason, last run and
check output. [How stages work](docs/stages.md)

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

## Get started

Start Docker with Compose, then clone Code Factory. On Windows, use
[WSL 2](docs/quickstart.md).

```sh
git clone https://github.com/ilovepixelart/code-factory.git
cd code-factory
```

Choose one mode. For your first agent run, use **Local mode** with your signed-in Claude Code
or Codex CLI. Check the [local prerequisites](docs/quickstart.md#local-mode) first.

```sh
sh scripts/start.sh --local
```

The board opens signed in. PostgreSQL runs in Docker. [Track a repository](docs/quickstart.md#track-a-repository),
configure its checks and [start your first agent](docs/quickstart.md#run-the-first-agent).

For **Server mode**, run the board and PostgreSQL together in Docker Compose and open the
one-time sign-in link printed in the terminal.

```sh
sh scripts/compose.sh
```

Each board serves one owner on loopback. Teams can [share tickets and delivery history through
PostgreSQL](docs/guides/shared-database.md) while each developer runs agents on their own machine.

## Try the demo

From a fresh clone of the default branch, run this on macOS, Linux or WSL 2 with Docker Compose
and curl installed. The demo uses a temporary database with fictional work and needs no model
account or GitHub token.

```sh
sh scripts/try-demo.sh
```

Open the private sign-in link, find **Gift cards** in **Tickets**, then open **Inbox** to answer
a question about expiry. Stop the demo with `sh scripts/try-demo.sh stop`.
[Demo walkthrough](https://github.com/ilovepixelart/code-factory/blob/main/docs/quickstart.md#sample-boards)

## Configuration

| Scope | Where it lives | Reference |
|---|---|---|
| The app | `CODE_FACTORY_*` variables in the environment or `.env.local` | [Environment settings](docs/reference/environment.md) |
| A tracked repository | `.code-factory/config.toml` in that repository | [Repository TOML](docs/reference/config.md) |

### Connect a client

| What | Where |
|---|---|
| The board | <http://127.0.0.1:4000> |
| Swagger UI | <http://127.0.0.1:4000/api/docs> |
| MCP over HTTP | `http://127.0.0.1:4000/mcp/` with `Authorization: Bearer <token>` |
| MCP over stdio | `uv run code-factory mcp` |

[MCP setup](docs/quickstart.md#mcp-clients) · [HTTP API](docs/api.md)

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.14, async throughout |
| HTTP and MCP | FastAPI, FastMCP (streamable HTTP and stdio), uvicorn |
| Data | PostgreSQL, SQLAlchemy asyncio with asyncpg, Alembic |
| Web app | Vue 3, Vue Router, Vite, Tailwind CSS, shadcn-vue on Reka UI, TypeScript |
| Tooling | uv, ruff, ty, import-linter, pytest with xdist, vitest, Playwright |

## Development

The gate runs the static checks, then pytest and the web checks side by side. Run it before
every commit:

```sh
sh scripts/gate.sh
```

Gate options, check runners and container images are in
[Development gates and runners](docs/guides/development.md). The rules for a change are in
[CONTRIBUTING.md](CONTRIBUTING.md), testing practice in [docs/testing.md](docs/testing.md) and
the module layout in [docs/architecture.md](docs/architecture.md).

## Project quality

[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https://raw.githubusercontent.com/ilovepixelart/code-factory/main/pyproject.toml)](https://github.com/ilovepixelart/code-factory/blob/main/pyproject.toml)
[![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Reliability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)

## Documentation

[Configuration](#configuration) · [Tech stack](#tech-stack) · [Development](#development) · [Project quality](#project-quality) · [License](#license)

| Topic | Pages |
|---|---|
| Using it | [Quickstart](docs/quickstart.md) · [Agents and harnesses](docs/agents.md) · [Stages](docs/stages.md) · [Analytics](docs/factory.md) |
| Reference | [Repository TOML](docs/reference/config.md) · [Environment settings](docs/reference/environment.md) · [CLI commands](docs/reference/commands.md) · [Feature map](docs/reference/feature-map.md) |
| Operating it | [Shared database](docs/guides/shared-database.md) · [Operations and troubleshooting](docs/guides/operations.md) · [API and authentication](docs/api.md) |
| How it works | [Follower](docs/follower.md) · [Runs](docs/runs.md) · [Checks](docs/checks.md) · [Delivery](docs/delivery.md) · [Board](docs/board.md) · [Tickets and memory](docs/store.md) |
| Building it | [Architecture](docs/architecture.md) · [Diagrams](docs/diagrams/) · [Development gates and runners](docs/guides/development.md) · [Contributing](CONTRIBUTING.md) |

## License

Code Factory is licensed under the [MIT License](LICENSE). See the
[third-party notices](THIRD_PARTY_NOTICES.md) for bundled assets.

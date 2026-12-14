# Code Factory

<p align="center"><img src="docs/assets/mark.svg" width="96" alt="Code Factory mark: a factory with a sawtooth roof"></p>

<p align="center"><strong>From ticket to merged code, with agents.</strong></p>

[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https://raw.githubusercontent.com/ilovepixelart/code-factory/main/pyproject.toml)](https://github.com/ilovepixelart/code-factory/blob/main/pyproject.toml)
[![License](https://img.shields.io/github/license/ilovepixelart/code-factory)](https://github.com/ilovepixelart/code-factory/blob/main/LICENSE)
\
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=coverage)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
\
[![Reliability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)

Give a coding agent a ticket and you can watch it work. Code Factory lets you follow what happens
after it stops: which commit it produced, which checks ran, what the reviewer found, and whether
the change merged.

Code Factory runs Claude Code or Codex in isolated Git checkouts and uses your project's own
checks. Your local board shows which tickets are moving and which decisions need you. A team
can share tickets and delivery history through PostgreSQL while each developer runs agents
on their own machine.

[Get started](#get-started) · [Try the demo](#try-the-demo) · [Project site](https://ilovepixelart.github.io/code-factory/)

![Code Factory showing fictional tickets in Spec, Build, Review and Merged](site/web/static/board.png)

## Try the demo

From a clone of this repository, with Docker Compose running, use a terminal on macOS,
Linux or WSL 2 and run the following command.

```sh
sh scripts/try-demo.sh
```

Open the private sign-in link. Find **Gift cards** in **Tickets**, then open **Inbox**
to see which decisions the agent needs. The demo uses fictional work and its own temporary
database. No model account or GitHub token is needed. Stop it with
`sh scripts/try-demo.sh stop`. [Demo walkthrough](docs/quickstart.md#sample-boards)

## Contents

- [How a ticket moves](#how-a-ticket-moves)
- [Features](#features)
- [Get started](#get-started)
- [Configuration](#configuration)
- [Tech stack](#tech-stack)
- [Development](#development)
- [Documentation](#documentation)
- [License](#license)

## How a ticket moves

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

1. **Spec.** File a ticket with the behavior you want. The agent records requirements and
   acceptance checks. When it needs a decision, you can answer in the Inbox.
2. **Build.** When dependencies and capacity allow, the factory assigns an eligible agent. It
   works in a checkout for that ticket. The board records its output and the check result for
   the commit.
3. **Review.** A reviewer examines the change. Findings can send the ticket back to Build for a
   repair. Each attempt keeps its own log.
4. **Merge.** For GitHub delivery, the factory checks the pull request and the commit it is
   about to merge. Repository settings determine when it needs owner approval.

A ticket can sit in Build while every agent is idle. Open the ticket to see its queue reason,
last run and check output. [How stages work](docs/stages.md)

## Features

| Area | What it does |
|---|---|
| Board | Columns with limits, cards, filters and saved views, and a ticket page with documents, activity and undo |
| Inbox | Everything that waits on the owner: questions, permission requests, memory proposals, stopped agents, failing and mergeable pull requests |
| Agents and runs | Claude Code or Codex in a worktree per ticket, with claims, permissions and a run log per attempt |
| Checks, review and delivery | The repository's own checks command, review runs and findings, GitHub pull requests and merge |
| Memory | Rules, decisions and lessons that agents load, proposed by agents and approved by the owner |
| Analytics | What merged, how long it took, whether it held, and what it cost |

Every module with its commands, MCP tools, tables and routes is in the generated
[feature map](docs/reference/feature-map.md).

## Get started

| I want to… | Start here |
|---|---|
| Explore a populated board before connecting an agent | [Run the sample board](docs/quickstart.md#sample-boards) |
| Give my first ticket to a local coding agent | [Install and start Local mode](docs/quickstart.md#local-mode), then [run the first agent](docs/quickstart.md#run-the-first-agent) |
| Share work across developer machines | [Connect two Factories to one database](docs/guides/shared-database.md) |
| Connect an MCP client or inspect the HTTP API | [Connect a client](docs/quickstart.md#mcp-clients) or [try the HTTP API](docs/api.md#try-the-api) |

The launch commands below run from the [source checkout](docs/quickstart.md#get-the-source).

| Mode | Use it when | Start |
|---|---|---|
| Local | You want to use a Claude Code or Codex CLI installed on your machine. PostgreSQL runs in Docker. | `sh scripts/start.sh --local` |
| Server | You want the board and PostgreSQL to run together in Docker Compose. | `sh scripts/compose.sh` |

Local mode opens the board signed in. Server mode prints a one-time sign-in link. Both serve a
single owner on loopback. Next, track a checkout, configure its checks and start a ticket.
[Prerequisites and first agent run](docs/quickstart.md)

| What | Where |
|---|---|
| The board | <http://127.0.0.1:4000> |
| Swagger UI | <http://127.0.0.1:4000/api/docs> |
| MCP over HTTP | `http://127.0.0.1:4000/mcp/` with `Authorization: Bearer <token>` |
| MCP over stdio | `uv run code-factory mcp` |

To look around without starting agents, run the demo board with `sh scripts/demo.sh`.

## Configuration

| Scope | Where it lives | Reference |
|---|---|---|
| The app | `CODE_FACTORY_*` variables in the environment or `.env.local` | [Environment settings](docs/reference/environment.md) |
| A tracked repository | `.code-factory/config.toml` in that repository | [Repository TOML](docs/reference/config.md) |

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

## Documentation

| Topic | Pages |
|---|---|
| Using it | [Quickstart](docs/quickstart.md) · [Agents and harnesses](docs/agents.md) · [Stages](docs/stages.md) · [Analytics](docs/factory.md) |
| Reference | [Repository TOML](docs/reference/config.md) · [Environment settings](docs/reference/environment.md) · [CLI commands](docs/reference/commands.md) · [Feature map](docs/reference/feature-map.md) |
| Operating it | [Operations and troubleshooting](docs/guides/operations.md) · [API and authentication](docs/api.md) |
| How it works | [Follower](docs/follower.md) · [Runs](docs/runs.md) · [Checks](docs/checks.md) · [Delivery](docs/delivery.md) · [Board](docs/board.md) · [Tickets and memory](docs/store.md) |
| Building it | [Architecture](docs/architecture.md) · [Diagrams](docs/diagrams/) · [Development gates and runners](docs/guides/development.md) · [Contributing](CONTRIBUTING.md) |

## License

Code Factory is licensed under the [MIT License](LICENSE). See the
[third-party notices](THIRD_PARTY_NOTICES.md) for bundled assets.

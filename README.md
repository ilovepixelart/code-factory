# Code Factory

[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https://raw.githubusercontent.com/ilovepixelart/code-factory/main/pyproject.toml)](https://github.com/ilovepixelart/code-factory/blob/main/pyproject.toml)
[![License](https://img.shields.io/github/license/ilovepixelart/code-factory)](https://github.com/ilovepixelart/code-factory/blob/main/LICENSE)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=coverage)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Reliability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=ilovepixelart_code-factory&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=ilovepixelart_code-factory)

Give a coding agent a ticket and you can watch it work. Code Factory lets you follow what happens after it stops: which commit it produced, which checks ran, what the reviewer found, and whether the change merged.

Code Factory is a single-owner board for your repositories. It runs Claude Code or Codex in isolated Git checkouts and uses your project’s own checks. Open the board to see which tickets are moving and which decisions need you.

[Get started](#get-started) · [Explore the sample board](docs/quickstart.md#sample-boards) · [Project site](https://ilovepixelart.github.io/code-factory/)

## How a ticket moves

1. **Spec.** File a ticket with the behavior you want. The agent records requirements and acceptance checks. When it needs a decision, you can answer in the Inbox.
2. **Build.** When dependencies and capacity allow, the factory assigns an eligible agent. It works in a checkout for that ticket. The board records its output and the check result for the commit.
3. **Review.** A reviewer examines the change. Findings can send the ticket back to Build for a repair. Each attempt keeps its own log.
4. **Merge.** For GitHub delivery, the factory checks the pull request and the commit it is about to merge. Repository settings determine when it needs owner approval.

A ticket can sit in Build while every agent is idle. Open the ticket to see its queue reason, last run and check output. [How stages work](docs/stages.md)

## Get started

From a source checkout, choose the mode that matches where you want to run the agents.

| Mode | Use it when | Start |
|---|---|---|
| Local | You want to use a Claude Code or Codex CLI installed on your machine. PostgreSQL runs in Docker. | `sh scripts/start.sh --local` |
| Server | You want the board and PostgreSQL to run together in Docker Compose. | `sh scripts/compose.sh` |

Local mode opens the board signed in. Server mode prints a one-time sign-in link. Both serve a single owner on loopback. Next, track a checkout, configure its checks and start a ticket. [Prerequisites and first agent run](docs/quickstart.md)

## Documentation

- [Agents and harnesses](docs/agents.md) · [Ticket and run diagrams](docs/diagrams/) · [Analytics](docs/factory.md)
- [Repository TOML](docs/reference/config.md) · [Environment settings](docs/reference/environment.md) · [CLI commands](docs/reference/commands.md)
- [Operations and troubleshooting](docs/guides/operations.md) · [API and authentication](docs/api.md)
- [Architecture](docs/architecture.md) · [Module and feature map](docs/reference/feature-map.md) · [Development gates and runners](docs/guides/development.md) · [Contributing](CONTRIBUTING.md)

[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

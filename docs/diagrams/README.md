# Diagrams

One picture per page, each read from the code its `Source:` line names. Start with the overviews;
the flows go one level deeper, with notes on what the code does not do yet.

## Overviews

| Page | What it shows |
|---|---|
| [system-overview.md](system-overview.md) | The owner, the agents, the board process, the database and GitHub |
| [module-map.md](module-map.md) | Every module, grouped by what it is for |
| [module-layers.md](module-layers.md) | The layers inside one module and the direction of imports |
| [factory-loop.md](factory-loop.md) | A follower pass and how the next ticket to start is chosen |
| [ticket-journey.md](ticket-journey.md) | The runs a ticket gets from Spec to merge, with the repair and fix loops |
| [delivery-pass.md](delivery-pass.md) | A delivery pass and the guards before a merge |

## Flows

| Flow | What it shows |
|---|---|
| [run-lifecycle.md](run-lifecycle.md) | A run from its start to its end and record |
| [permission-request.md](permission-request.md) | A run's permission request, settled by policy, rules, the reviewer or the owner |
| [ticket-stages.md](ticket-stages.md) | A ticket's columns and what moves or refuses a move |
| [push-and-reply.md](push-and-reply.md) | A push message and the reply link that answers it |
| [mcp-request.md](mcp-request.md) | An MCP tool call with a bearer token |
| [inbox.md](inbox.md) | How the Inbox is gathered from each section's owner |

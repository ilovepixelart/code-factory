# System overview

Who talks to the board and what the board talks to: one process, one database, and the loops that
move work while nobody is clicking.

Source: `src/code_factory/app.py`, `src/code_factory/platform/web/app.py`,
`src/code_factory/platform/mcp/http.py`, `src/code_factory/hooks/routes.py`, and the `_background`
function of each module's `module.py`

```mermaid
flowchart LR
    accTitle: System overview
    accDescr: The owner and the agents reach one board process, which uses PostgreSQL, Git and GitHub.

    owner(["Owner"])
    agent(["Claude Code or Codex<br>in a ticket's worktree"])
    github(["GitHub"])

    subgraph served["code-factory serve"]
        web["Vue app"]
        api["HTTP API<br>/api"]
        mcp["MCP server<br>/mcp"]
        hooks["Hook routes<br>/api/hooks"]
        loops["Background loops"]
        services["Module services"]
    end

    db[("PostgreSQL")]
    git[("Git checkouts<br>and worktrees")]

    owner --> web --> api --> services
    agent -->|"tool calls with a run token"| mcp --> services
    agent -->|"permission requests, news, recall"| hooks --> services
    loops --> services
    services --> db
    services --> git
    services -->|"gh"| github
    services -->|"starts and ends"| agent
```

## Notes

- The web app, the API, the MCP server and the loops are one process. Nothing else has to run
  beside it except PostgreSQL.
- An agent never opens the database. It reads and writes a ticket through MCP tools with a token
  bound to its run. [MCP request](mcp-request.md) shows one call.
- The background loops are the follower, the delivery pass, the stage observer, the checks
  supervisor and the run keeper, among others. [The factory loop](factory-loop.md) and
  [the delivery pass](delivery-pass.md) show the two that move a ticket.
- GitHub is reached through the `gh` command line, for pull requests, merges and issue intake.

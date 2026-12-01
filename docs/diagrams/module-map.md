# Module map

Every module of the app, grouped by what it is for. The groups are a reading aid: the code has
no such grouping, only the build order in `MODULES`.

Source: `src/code_factory/app.py` (`MODULES`), each module's `module.py`

```mermaid
flowchart TB
    accTitle: Module map
    accDescr: The app's modules in five groups, all built on the platform kernel.

    subgraph work["Tickets and the board"]
        direction TB
        tickets
        ticket_writes
        stages
        talk
        timeline
        undo
        board
        inbox
        push
        screens
        tickets ~~~ ticket_writes ~~~ stages ~~~ talk ~~~ timeline ~~~ undo ~~~ board ~~~ inbox ~~~ push ~~~ screens
    end

    subgraph running["Agents and runs"]
        direction TB
        agents
        team
        runs
        hooks
        sessions
        broker
        follower
        agents ~~~ team ~~~ runs ~~~ hooks ~~~ sessions ~~~ broker ~~~ follower
    end

    subgraph shipping["Verification and delivery"]
        direction TB
        git
        repositories
        checks
        delivery
        releases
        git ~~~ repositories ~~~ checks ~~~ delivery ~~~ releases
    end

    subgraph learning["Memory and measurement"]
        direction TB
        memory
        memory_extras
        evals
        metrics
        factory
        memory ~~~ memory_extras ~~~ evals ~~~ metrics ~~~ factory
    end

    subgraph base["Foundation"]
        direction TB
        auth
        settings
        health
        about
        commands
        sample
        auth ~~~ settings ~~~ health ~~~ about ~~~ commands ~~~ sample
    end

    platform["platform: the shared kernel"]

    work --> platform
    running --> platform
    shipping --> platform
    learning --> platform
    base --> platform
```

## Notes

- A module reaches another only through that module's `service` and `models`.
  [Module layers](module-layers.md) shows the inside of one.
- `platform` imports no module. Every module may import it.
- What each module does, with its commands, MCP tools, tables and routes, is in the generated
  [feature map](../reference/feature-map.md).
- `tests/unit/test_diagram_pages.py` fails when a module is missing from this page or the page
  names one that no longer exists.

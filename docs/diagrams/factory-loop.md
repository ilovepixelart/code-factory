# The factory loop

What the follower does on every pass, and how it decides which ticket starts next.

Source: `src/code_factory/follower/service/__init__.py`, `src/code_factory/follower/rules/queue.py`,
`src/code_factory/follower/service/neighbours.py`, `src/code_factory/follower/module.py`

## One pass

The follower runs a pass every `CODE_FACTORY_FOLLOWER_SECONDS` (default 5), or at once when it is
woken. Only the leader of the database runs it.

```mermaid
flowchart TB
    accTitle: One follower pass
    accDescr: The seven steps of a follower pass, run in order and then repeated.

    wait(["Wait for the period<br>or a wake"])
    collect["collect<br>end finished runs"]
    keep_leases["keep_leases<br>keep the team's claims"]
    observe["observe<br>read each ticket's stage"]
    file_failures["file_failures<br>file failure tickets"]
    start_queued["start_queued<br>plan the queue,<br>start what may run"]
    file_recurring["file_recurring<br>file recurring tickets"]
    file_scorers["file_scorers<br>file scorer findings"]

    wait --> collect --> keep_leases --> observe --> file_failures
    file_failures --> start_queued --> file_recurring --> file_scorers --> wait
```

A step that fails is logged and the rest of the pass still runs. Each step is bounded by 120
seconds.

## Which ticket starts

`start_queued` sorts the ready tickets and gives each one either a start or the reason it waits.
That reason is the queue note the card shows.

```mermaid
flowchart TB
    accTitle: Which ticket starts
    accDescr: The checks a ticket passes before the follower starts a run for it.

    card(["A ticket on the board"])
    ready{"Ready?<br>work is due, no run active,<br>no unanswered question,<br>not halted or blocked,<br>budget left"}
    skip(["Not in the queue"])
    order["Sort: priority, review first,<br>rank, ticket number"]
    hold{"Held?<br>intake, repair or spec not ready,<br>usage limit, failed runs waiting"}
    note(["Waits with that reason"])
    cap{"Room?<br>repository slots, all agents,<br>column limit"}
    rule{"Does the team<br>name an agent?"}
    start(["Start the run"])
    refused(["not started: the refusal"])

    card --> ready
    ready -->|"no"| skip
    ready -->|"yes"| order --> hold
    hold -->|"yes"| note
    hold -->|"no"| cap
    cap -->|"no"| note
    cap -->|"yes"| rule
    rule -->|"no"| note
    rule -->|"yes"| start
    start -->|"refused"| refused
```

## Notes

- [The follower](../follower.md) describes the module in prose.
- A ticket whose newest runs failed in a row waits longer after each failure. After 5 failed
  runs in a row it waits for the owner (`FAILURES_CAP`).
- A started ticket counts against the caps for the tickets sorted after it in the same pass.
- [Run lifecycle](run-lifecycle.md) shows what a start does.
- `tests/unit/test_diagram_pages.py` fails when the pass diagram and `STEPS` name different steps.

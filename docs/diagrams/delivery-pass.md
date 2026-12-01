# The delivery pass

How a finished branch becomes a pull request and how the board decides to merge it.

Source: `src/code_factory/delivery/service/__init__.py`, `src/code_factory/delivery/service/shipping.py`,
`src/code_factory/delivery/service/merging.py`, `src/code_factory/delivery/rules/merge.py`,
`src/code_factory/delivery/module.py`

## One pass

The pass runs every `CODE_FACTORY_DELIVERY_SECONDS` (default 10). A step that fails is logged and
the rest still run.

```mermaid
flowchart TB
    accTitle: One delivery pass
    accDescr: The five steps of a delivery pass, run in a fixed order.

    record_opened["record_opened<br>record pull requests<br>opened by hand"]
    ship_finished["ship_finished<br>push finished branches,<br>open their pull requests"]
    refresh_pulls["refresh_pulls<br>read each open pull request<br>from GitHub"]
    ship_added["ship_added<br>push new repair commits"]
    merge_finished["merge_finished<br>merge what every guard allows"]

    record_opened --> ship_finished --> refresh_pulls --> ship_added --> merge_finished
```

## May it merge

Every guard reads the same commit: the one the board shipped. The first failing guard gives the
reason the ticket shows.

```mermaid
flowchart TB
    accTitle: May a pull request merge
    accDescr: The guards a pull request passes, in order, before the board merges it.

    pull(["A recorded pull request"])
    open{"Open, not a draft,<br>CI passed or none?"}
    base{"Merges into the<br>default branch?"}
    checked{"Board checks passed on this head?<br>asked when checks are configured"}
    head{"Head is still the commit<br>the board shipped?"}
    live{"Live read from GitHub:<br>same base and head, open,<br>merge state CLEAN?"}
    policy{"Automatic merge:<br>does the policy hold it?"}
    wait(["Not merged, with the reason"])
    merged(["gh pr merge,<br>matching the shipped commit"])

    pull --> open
    open -->|"no"| wait
    open -->|"yes"| base
    base -->|"no"| wait
    base -->|"yes"| checked
    checked -->|"no"| wait
    checked -->|"yes"| head
    head -->|"no"| wait
    head -->|"yes"| live
    live -->|"no"| wait
    live -->|"yes"| policy
    policy -->|"held"| wait
    policy -->|"clear"| merged
```

## Notes

- [Delivery](../delivery.md) describes the module in prose.
- The merge names the shipped commit (`--match-head-commit`), so a pull request whose head moved
  after the board read it is not merged.
- A policy hold that needs the owner shows in the Inbox. An owner's own merge skips the retry
  wait and can resolve a hold the automatic merge left.
- A branch is not pushed when a secret is found in its name, a commit message or a changed path.
- `tests/unit/test_diagram_pages.py` fails when the pass diagram and `STEPS` name different steps.

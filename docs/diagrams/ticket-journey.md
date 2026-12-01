# A ticket's runs

The runs a ticket gets from Spec to merge, and the loops that send it back. Optional runs are on
only when the repository's settings turn them on.

Source: `src/code_factory/follower/rules/queue.py`, `src/code_factory/follower/service/repairs.py`,
`src/code_factory/stages/models.py` (`ReviewDecision`), `src/code_factory/delivery/service/__init__.py`

```mermaid
flowchart TB
    accTitle: A ticket's runs
    accDescr: The runs a ticket gets from Spec to merge, with the repair and fix loops.

    filed(["Ticket filed in Spec"])
    spec["Spec run<br>requirements and acceptance checks"]
    read["Read run<br>optional: a second reader of the spec"]
    build["Build run<br>commits on the ticket's branch"]
    critique["Critique run<br>optional, once after a Build run"]
    checks{"Checks on the commit"}
    repair["Repair run<br>fix the failing checks<br>or a merge conflict"]
    ship["Push the branch,<br>open the pull request"]
    roles["Review role runs<br>optional: for example qa, security"]
    review{"Review run"}
    fix["Fix run in Build"]
    owner(["Waits for the owner"])
    merge(["Merge"])

    filed --> spec --> read --> build --> checks
    build -.-> critique
    checks -->|"failed"| repair --> checks
    checks -->|"passed"| ship --> roles --> review
    review -->|"changes"| fix --> checks
    review -->|"halt"| owner
    review -->|"pass"| merge
```

## Notes

- The read run is due before the first Build run, until one succeeds after the latest Spec run.
  The critique run is due once after a Build run ended, before the ticket's next Build run.
- Review role runs are due until each succeeds after the latest Build run started. A failed one
  is tried again.
- A review run is due when the ticket is in Review and no review ran since its last Build run.
- A fix run is due after a review returned the ticket to Build, until a run started after the
  return makes a commit.
- Pushing the branch does not wait for the checks: delivery ships a ticket in Build or Review
  when the repository's `ship` switch is on. The diagram shows the usual order.
- An agent can ask the owner a question during any run. The ticket then waits in the Inbox and
  no new run starts until the question is answered.
- [Ticket stages](ticket-stages.md) shows the columns. [The delivery pass](delivery-pass.md)
  shows the merge.

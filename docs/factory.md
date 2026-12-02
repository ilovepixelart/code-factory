# The factory module

`code_factory.factory` answers "what did a cohort of work cost and how did it go": runs, pull
requests, cycle time, cost per pull request and scorer cards. Factory stores the owner's
explicitly recorded time and rate per merged pull request. Everything else comes from the
modules that own the facts through `factory/ports.py`.
Routes are in `factory/routes.py` (`/api/factory/*`); the figures are pure functions in
`factory/rules/`, each pinned by the hand-worked fixture in `tests/support/factory_values.py`.

## Providers

The factory reads runs and costs from Runs, pull requests from Delivery, and scorer answers from
Evals. The self-improvement provider reports unavailable because there is no source of
self-improvement pull requests. The composition root wires these providers to the factory's ports.
Flow reads its pull request chart from `/api/factory/prs/series`, using the same rolling UTC
range duration as the rest of Analytics. The chart groups outcomes by the date each pull request
opened. A provider failure returns HTTP 503 with the reason.

## Definitions that decide the numbers

- The Analytics UI opens on seven days. When a client omits the range from a Factory API request,
  the API supplies its own default.
- A range is half open `[from, to)` in UTC; default the 30 days up to now, at most 366 days.
- The cohort is the pull requests opened in the range. Delivery keeps each URL's facts when its
  ticket changes to another pull request. A merge after `to` still counts as merged for its cohort.
  A merge stamped after `now` counts as open.
- Upgrades recover the last snapshot for each ticket and older merges with both opening and
  merge events. Older replaced pull requests without enough evidence for an outcome are absent.
- "Merged in period" counts merges inside the range whenever the pull request opened, so it can
  exceed the cohort's merged count.
- A pull request's cost is its ticket's priced runs started before it ended, divided by the
  ticket's number of recorded pull requests. A closed pull request stops accumulating cost and
  repair requests at its first observed closure. A run with no recorded cost is unpriced.
  An explicit 0.0 is priced. Measurement spend covers recorded suite and judge costs. It totals
  the known portion when some measurements are unpriced and returns null when none are priced.
  Older default zeros had no evidence of measurement and are migrated to unknown. See
  [Recording a completed evaluation](agents.md#recording-a-completed-evaluation).
- A negative duration is dropped, never clamped to zero.
- Medians, not means; stage medians do not add up to the total median.

The numbers choose which runs to investigate; they do not prove a cause.

## Inspect one ticket's evidence

From the checkout, run `uv run python scripts/ticket_evidence.py REPOSITORY CF-1` using the
board's database configuration. The command prints a local JSON report from one read-only
database snapshot. It includes current intent, document versions, run attempts, produced
commits, check states and verdicts, review findings and decisions, repair rounds, and recorded
pull request history. Log paths identify local evidence files. The report can contain private
ticket text and findings.

The report separates memory selected by the recall budget from the entries in the final
formatted hook response. Each ticket-backed response records its character count, content hash,
and the IDs and hashes of included entries. On-demand searches record the IDs and hashes of
the rows returned on that page. These receipts describe what Factory returned. They cannot
establish whether a model acted on a lesson. Older runs can lack receipts. Use the run ID to
look up the launch harness and starting commit.

A check names a producer only when the same repository and ticket record that commit as a run
output. Multiple matching runs remain visible. A lost check has no verdict. A run exit code
describes the agent process, while a check verdict describes the checked commit.

The ticket's Checks panel links to the logs of every run on that ticket and repository that
recorded the checked commit as output. It shows “Commit producer unknown” when there is no
match. A run that only started from the commit does not qualify.

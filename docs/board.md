# The board

`src/code_factory/board` answers every read the web app makes about the work as a whole: the board,
the filtered ticket list, one ticket's page, the archive, the repositories and the saved views. It
owns no ticket data: it assembles other modules' services and decides the words a card says.
Routes are `board/routes.py`; the service is `board/service/`; the pure rules are `board/rules/`
(tests in `tests/unit/board/` and `tests/integration/board/`).

## Reads

| Method | Reads |
|---|---|
| `board()` | tickets, stage assessments, open questions, sessions, runs, checks, pull requests, claims |
| `tickets(filters)` | the same cards, filtered by `TicketsFilter` |
| `ticket_page(repository, id)` | one card plus documents, talk and history, review verdict |
| `archive(query)` | tickets and stage assessments, release names |
| `month_budget`, `evidence_summary` | what the page shows, for other modules (the delivery module reads the summary) |

A read writes nothing (`tests/integration/board/test_board_page_service.py` spies on the statements)
and keeps no cache: the number of statements is the same at 10 and at 40 tickets. The services
answer in separate units of work, so one answer may combine states a few milliseconds apart.
When a change arrives over the live WebSocket, the board requests a fresh snapshot. The route
returns HTTP 304 when the snapshot still matches the browser's ETag.

Drag a card within a column to save its position. The order survives a reload even when cards
from several repositories share the column. If someone edits the board while you are dragging,
the browser refreshes after you release the card.

Card assembly matches live sessions and subagents in one pass over each list. A session can
match a ticket by worktree or branch. When both match, the card shows one chip. Tickets sharing
a branch can each show the same session. The order on every card follows the source list.

## Ports

At startup, `board_sources` in `board/module.py` resolves the registered queue, run, check,
delivery and column-limit providers. A board read combines their answers with ticket and stage
records. A ticket in Build can have no active run. Its queue reason explains what the follower
decided on its last pass. See [ticket stages](diagrams/ticket-stages.md) and the
[run lifecycle](diagrams/run-lifecycle.md).

## Rules worth knowing

- A card is built from `CardFacts` by `rules/card.py`; a key a card has nothing to say for
  (`spent_estimated`, `delivery_event`, `checks_configured`, `queue`, `overlap`, `holder`) is
  absent, never null. `spent` is the integer 0 when no run exists.
- A queued ticket can show an overlap hint when its title or description names a file or folder
  changed by another open pull request in the same repository. Delivery records the paths during
  its pull refresh. The hint is advisory and uses the latest recorded file list.
- Column order is rank (0 last), then the natural order of the id (`rules/order.py`).
- A card's stage is the stages module's assessment; a ticket the assessment names `released` has no
  card and appears in the archive.
- `stage_since` is the newest `stage` record into the ticket's column, else its creation; an
  archived ticket's `archived_at` is the release publish time, else its last `archived` record, else
  its last record (`ActivityService.latest_marks`, `rules/marks.py`). An edit changes neither.
- A read awaits its sources one after another, a fixed number of reads however many tickets there
  are. The tests give every service units of work on one shared connection, where concurrent reads
  interleave their savepoints and fail, so the reads are not fanned out in a task group.

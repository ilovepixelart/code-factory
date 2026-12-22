"""The Sessions page and the ingest at the sizes the spec names."""

import json
import statistics
import time
from collections.abc import Sequence

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.platform.text import Paging
from code_factory.sessions.models import Event
from code_factory.sessions.repository import LedgerRepository
from code_factory.sessions.repository import ledger as event_ledger
from code_factory.sessions.rules.timeline import VISIBLE_EVENTS
from code_factory.sessions.service import SessionService
from sessions_values import NOW

# The design target is 0.3 s and the page took about 0.1 s measured alone; the suite runs beside
# other workers and coverage, so the test only guards against a change of order of magnitude.
PAGE_BUDGET_S = 1.0
# The spec's target for deriving a window of 5,000 events; the median of several runs, because
# one run beside other workers can be slowed several times over by a scheduler pause.


async def test_a_page_with_ended_sessions_at_5000_sessions_answers_within_the_budget(
    sessions: SessionService, db_session: AsyncSession
) -> None:
    await db_session.execute(
        text(
            "insert into session_views (session_id, state, last_event_at, last_seq, window_seq, "
            "cwd, repository, branch, transcript, rules_version, view) "
            "select 's' || g, 'idle', to_timestamp(:at - g), g, g, '/w/r' || (g % 20), "
            "'r' || (g % 20), 'main', '', 1, "
            "jsonb_build_object('session_id', 's' || g, 'cwd', '/w/r' || (g % 20), "
            "'state', 'idle', 'last_event_at', :at - g, 'last_prompt', repeat('x', 300)) "
            "from generate_series(1, 5000) as g"
        ),
        {"at": NOW - 100},
    )
    took = []
    for _ in range(3):
        started = time.perf_counter()
        page = await sessions.list_sessions(Paging(1, 50), ended=True)
        took.append(time.perf_counter() - started)
        assert isinstance(page, dict)
        assert page["total"] == 5000
    assert statistics.median(took) < PAGE_BUDGET_S, json.dumps({"seconds": took})


async def test_a_long_session_only_decodes_the_requested_timeline_suffix(
    db_session: AsyncSession,
) -> None:
    ledger = LedgerRepository(db_session)
    assert await ledger.timeline_suffix("absent", VISIBLE_EVENTS, 500, None) == ([], 0, 0)
    await db_session.execute(
        text(
            "insert into session_events (session_id, event, captured_at, "
            "spool, spool_offset, payload) "
            "select 'long', case when g % 2 = 1 then 'UserPromptSubmit' else 'Stop' end, "
            "now(), 'timeline-window', g, json_build_object('text', repeat('x', 2000)) "
            "from generate_series(1, 5000) as g order by g"
        )
    )
    events, total, earlier = await ledger.timeline_suffix("long", VISIBLE_EVENTS, 500, None)
    assert (len(events), total, earlier) == (500, 5000, 2250)
    assert events[0].name == "UserPromptSubmit"
    assert events[-1].name == "Stop"


@pytest.mark.parametrize(
    ("boundary", "output"),
    [
        ("PostToolUseFailure", "failed"),
        ("UserPromptSubmit", None),
        ("Stop", None),
        ("SubagentStop", "later"),
    ],
)
async def test_expanding_one_call_stops_at_its_result_or_turn_boundary(
    sessions: SessionService,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
    output: str | None,
) -> None:
    await db_session.execute(
        text("""
            insert into session_events (
                session_id, agent_id, event, captured_at, spool, spool_offset, payload
            )
            select 'long', case when g in (2, 3) then 'other' end,
                   case g when 1 then 'PreToolUse' when 3 then 'Stop' when 5 then :boundary
                          else 'PostToolUse' end,
                   now(), 'expanded', g,
                   json_build_object('tool_name', 'Read', 'tool_input', 'input',
                       'tool_use_id', case when g = 4 or g between 6 and 39 then 'y' else 'x' end,
                       'error', 'failed', 'tool_response', 'later')
            from generate_series(1, 5000) as g order by g
        """),
        {"boundary": boundary},
    )
    seq = await db_session.scalar(
        text("select min(seq) from session_events where spool='expanded'")
    )
    assert isinstance(seq, int)
    decoded: list[int] = []
    original = event_ledger._event

    def counted(row: Sequence[object]) -> Event:
        event = original(row)
        decoded.append(event.seq)
        return event

    monkeypatch.setattr(event_ledger, "_event", counted)
    assert await sessions.call("long", seq) == {"tool": "Read", "input": "input", "output": output}
    limit = 40 if boundary == "SubagentStop" else 5
    assert 1 <= len(decoded) <= limit
    assert await db_session.scalar(text("select 1")) == 1

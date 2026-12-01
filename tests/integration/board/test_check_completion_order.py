"""A late check on an older commit cannot change what the ticket or follower sees."""

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI

from board_fakes import FakeDelivery
from code_factory.board.models import PullFacts
from code_factory.board.module import board_sources
from code_factory.board.service import BoardService
from code_factory.checks.adapters.logs import LogFiles
from code_factory.checks.service import CheckService
from code_factory.follower.service.repairs import repair_for
from code_factory.platform.db import UnitOfWork
from code_factory.runs.repository import RunRepository
from code_factory.tickets.models import NewActivity
from code_factory.tickets.service import ActivityService
from runs_values import a_run


@pytest.mark.parametrize("current_code", [0, 1], ids=["current-pass", "current-fail"])
@pytest.mark.parametrize(
    "stale_last", [True, False], ids=["old-finishes-last", "new-finishes-last"]
)
async def test_check_result_tracks_pr_head(  # noqa: PLR0913
    app: FastAPI,
    uow: UnitOfWork,
    board_ids: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    current_code: int,
    stale_last: bool,
) -> None:
    ticket = board_ids["A bug in flight"]
    number = int(ticket.split("-")[1])
    services = app.state.services
    activity = services.get(ActivityService)
    checks = services.get(CheckService)
    logs = LogFiles(tmp_path)
    monkeypatch.setattr(checks, "_logs", logs)
    heads = ["B", "A"] if stale_last else ["A", "B"]
    for idx, commit in enumerate(heads):
        log = logs.path_for("sample", ticket, idx)
        await logs.write(log, f"diagnostic {commit}")
        code = current_code if commit == "B" else 1 - current_code
        await activity.append(
            ticket,
            NewActivity(
                kind="checks",
                data={
                    "commit": commit,
                    "exit_code": code,
                    "log": str(log),
                    "tree": commit,
                },
            ),
            by="checks",
        )
        async with uow() as session:
            await RunRepository(session).insert(
                a_run(number, f"builder-{commit}", commits=[commit], exit_code=0)
            )
    # A fresh board reads persisted completions after both workers finish.
    sources = replace(board_sources(services), delivery=FakeDelivery({ticket: PullFacts(head="B")}))
    board = BoardService(sources, uow)
    page = await board.ticket_page("sample", ticket)
    failed = await checks.repair_failures({ticket: "B"})
    assert bool(repair_for("B", None, check_failed=ticket in failed)) == bool(current_code)
    assert page["card"]["check"] == {"commit": "B", "passed": current_code == 0}
    assert page["check"]["commit"] == "B"
    assert page["check"]["exit_code"] == current_code
    assert page["check"]["producer_run_ids"] == ["builder-B"]
    assert page["check_log"] == ("diagnostic B" if current_code else "")
    assert page["summary"]["gate"]["commit"] == "B"
    assert (await board.evidence_summary(ticket))["gate"]["commit"] == "B"
    history = await activity.list_activity(ticket, kinds=["checks"])
    assert [item.data["commit"] for item in history.items] == heads

    # The next pushed commit has no result yet. The previous completion stays in history.
    unchecked = replace(sources, delivery=FakeDelivery({ticket: PullFacts(head="C")}))
    pending = await BoardService(unchecked, uow).ticket_page("sample", ticket)
    assert pending["check"] is None
    assert pending["check_log"] == ""
    assert pending["summary"]["gate"] is None
    assert not await checks.repair_failures({ticket: "C"})

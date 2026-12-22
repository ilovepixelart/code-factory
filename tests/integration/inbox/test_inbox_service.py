"""The inbox over the real services of the app: a question and a failing pull request show."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncConnection

from checks_support import write_config
from code_factory.delivery.models import PullReading
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.service import DeliveryService
from code_factory.follower.service import QueueService
from code_factory.inbox.service import InboxService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import SPAWN_FAILED_CODE
from code_factory.runs.repository import RunRepository
from code_factory.runs.service import HALTED, RunService
from code_factory.screens.service import ScreensService
from code_factory.talk.models import Reply
from code_factory.talk.service import TalkService
from code_factory.tickets.models import NewActivity, NewTicket
from code_factory.tickets.service import ActivityService, TicketService
from git_support import git, make_repo
from record_sql import recorded
from runs_values import a_run


async def test_an_open_question_and_a_failing_pull_request_wait_on_the_owner(
    app: FastAPI, uow: UnitOfWork
) -> None:
    services = app.state.services
    tickets = services.get(TicketService)
    asked = await tickets.create(NewTicket(repository="sample", title="Pick a palette"), by="o")
    failing = await tickets.create(NewTicket(repository="sample", title="Retry uploads"), by="o")
    await services.get(TalkService).ask(asked.id, "Which colour?", [], by="agent")
    url = "https://github.com/o/r/pull/13"
    async with uow() as session:
        await DeliveryRepository(session).record_pull(
            failing.id, "sample", url, PullReading(state="open", ci="failed"), datetime.now(UTC)
        )

    page = await services.get(InboxService).page()

    assert [i["question"]["text"] for i in page["questions"]] == ["Which colour?"]
    assert [(i["kind"], i["reason"], i["ticket"]["id"]) for i in page["failing"]] == [
        ("failing", url, failing.id)
    ]
    assert await services.get(InboxService).count() == {
        "count": 2,
        "latest": page["latest"],
    }
    assert page["count"] == 2
    assert page["latest"] in {
        f"{asked.id} asks: Which colour?",
        f"{failing.id}: CI failed on its pull request",
    }
    assert (await services.get(InboxService).waiting_ticket_ids()) == {asked.id, failing.id}


async def _green_pull(
    app: FastAPI, uow: UnitOfWork, root: Path, fields: dict[str, int | str] | None = None
) -> str:
    """A ticket of the tracked `sample`: its pull request open, green, at its shipped head."""
    services = cast("Services", app.state.services)
    await services.get(RepositoryService).track(root)
    ticket = await services.get(TicketService).create(
        NewTicket(repository="sample", title="Add subtract"), by="o"
    )
    head = git(root, "rev-parse", "HEAD")
    async with uow() as session:
        store = DeliveryRepository(session)
        await store.record_pull(
            ticket.id,
            "sample",
            "https://github.com/o/r/pull/1",
            PullReading.model_validate(
                {"state": "open", "ci": "passed", "head": head, **(fields or {})}
            ),
            datetime.now(UTC),
        )
        await store.set_shipped(ticket.id, head)
    return ticket.id


async def test_an_open_pull_is_idle_after_two_days_without_a_host_update(
    app: FastAPI, uow: UnitOfWork
) -> None:
    services = app.state.services
    ticket = await services.get(TicketService).create(
        NewTicket(repository="sample", title="Review the update"), by="o"
    )
    now = datetime.now(UTC)
    last_update = now - timedelta(days=3)
    url = "https://github.com/o/r/pull/13"
    async with uow() as session:
        await DeliveryRepository(session).record_pull(
            ticket.id, "sample", url, PullReading(state="open", updated_on_host=last_update), now
        )

    page = await services.get(InboxService).page()

    assert [item["since"] for item in page["idle"]] == [last_update.timestamp()]
    assert page["count"] == 1


async def test_question_response_time_counts_the_first_answer_only(
    app: FastAPI, uow: UnitOfWork
) -> None:
    services = app.state.services
    ticket = await services.get(TicketService).create(
        NewTicket(repository="sample", title="Ask once"), by="o"
    )
    asked_at = datetime.now(UTC)
    q = await TalkService(uow, clock=lambda: asked_at).ask(ticket.id, "Which colour?", [], by="a")
    for seconds, replace in [(60, False), (120, True)]:
        answered_at = asked_at + timedelta(seconds=seconds)
        talk = TalkService(uow, clock=lambda at=answered_at: at)
        await talk.answer(
            q.question_id, Reply(text="Green"), replace=replace, by="o", channel="http"
        )

    wait = await services.get(TalkService).question_wait(asked_at, asked_at + timedelta(minutes=5))

    assert wait.answered == 1
    assert wait.median_seconds == 60


async def test_a_green_pull_request_is_ready_to_merge_when_the_board_runs_no_checks(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    ticket = await _green_pull(app, uow, make_repo(tmp_path))

    page = await app.state.services.get(InboxService).page()

    assert [i["ticket"]["id"] for i in page["mergeable"]] == [ticket]


async def test_failed_factory_check_surfaces_only_for_the_current_pull_head(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    root = make_repo(tmp_path)
    write_config(root, "[checks]\ncommand = 'true'\n")
    ticket = await _green_pull(app, uow, root)
    head = git(root, "rev-parse", "HEAD")
    activity = app.state.services.get(ActivityService)
    inbox = app.state.services.get(InboxService)

    async def record(commit: str, code: int) -> None:
        await activity.append(
            ticket, NewActivity(kind="checks", data={"commit": commit, "exit_code": code}), by="o"
        )

    await record("old-head", 1)
    assert (await inbox.page())["failing"] == []
    await record(head, 1)
    page = await inbox.page()
    assert [(i["ticket"]["id"], i["note"]) for i in page["failing"]] == [
        (ticket, "Factory checks failed on this commit")
    ]
    assert page["mergeable"] == []
    assert page["latest"] == f"{ticket}: Factory checks failed on this commit"
    assert (await inbox.count())["count"] == 1
    await record(head, 0)
    assert (await inbox.page())["failing"] == []


async def test_a_merge_item_carries_the_pull_requests_size_when_github_counted_it(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    size: dict[str, int | str] = {"additions": 1240, "deletions": 380, "changed_files": 27}
    await _green_pull(app, uow, make_repo(tmp_path), size)

    page = await app.state.services.get(InboxService).page()

    assert [i["size"] for i in page["mergeable"]] == [size]


async def test_a_merge_item_without_a_count_has_no_size(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    await _green_pull(app, uow, make_repo(tmp_path))

    page = await app.state.services.get(InboxService).page()

    assert [i["size"] for i in page["mergeable"]] == [None]


async def test_a_pull_request_waiting_for_the_boards_checks_is_not_ready_to_merge(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    root = make_repo(tmp_path)
    write_config(root, "[checks]\ncommand = 'true'\n")
    await _green_pull(app, uow, root)

    page = await app.state.services.get(InboxService).page()

    assert page["mergeable"] == []


async def test_a_repository_that_merges_on_its_own_asks_the_owner_only_when_a_hold_names_it(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo(tmp_path)
    write_config(root, "[agents]\nmerge_approval = false\n")
    ticket = await _green_pull(app, uow, root)
    head = git(root, "rev-parse", "HEAD")
    delivery = app.state.services.get(DeliveryService)
    holds = {(ticket, head): "the change touches a sensitive path"}
    monkeypatch.setattr(delivery, "owner_hold", lambda t, h: holds.get((t, h), ""))

    page = await app.state.services.get(InboxService).page()

    assert [(i["ticket"]["id"], i["note"]) for i in page["mergeable"]] == [
        (ticket, "the change touches a sensitive path")
    ]


async def test_a_repository_that_merges_on_its_own_leaves_an_unheld_pull_to_the_board(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    root = make_repo(tmp_path)
    write_config(root, "[agents]\nmerge_approval = false\n")
    await _green_pull(app, uow, root)

    page = await app.state.services.get(InboxService).page()

    assert page["mergeable"] == []


async def _refused_by_the_halt(
    app: FastAPI, uow: UnitOfWork, reason: str, *, exit_code: int = -1
) -> str:
    """A ticket whose newest run ended before its process started, with `reason`."""
    services = cast("Services", app.state.services)
    ticket = await services.get(TicketService).create(
        NewTicket(repository="sample", title="Wait for the hold"), by="o"
    )
    now = datetime.now(UTC)
    async with uow() as session:
        await RunRepository(session).insert(
            a_run(
                ticket.number,
                f"{ticket.number:012d}",
                exit_code=exit_code,
                ended_at=now,
                started_at=now,
                halted=reason,
            )
        )
    return ticket.id


async def test_a_run_refused_by_the_hold_is_stopped_while_agents_are_held(
    app: FastAPI, uow: UnitOfWork
) -> None:
    ticket = await _refused_by_the_halt(app, uow, HALTED)
    await app.state.services.get(RunService).stop_all("owner:owner")

    page = await app.state.services.get(InboxService).page()

    assert [(i["reason"], i["ticket"]["id"]) for i in page["stopped"]] == [(HALTED, ticket)]


async def test_a_run_refused_by_the_hold_leaves_the_stopped_agents_once_they_resume(
    app: FastAPI, uow: UnitOfWork
) -> None:
    ticket = await _refused_by_the_halt(app, uow, HALTED)
    other = await _refused_by_the_halt(app, uow, "agent failed (exit 1)")
    runs = app.state.services.get(RunService)
    await runs.stop_all("owner:owner")
    await app.state.services.get(QueueService).write(
        {ticket: HALTED, other: HALTED}, datetime.now(UTC), owner={ticket, other}
    )
    await runs.resume()

    page = await app.state.services.get(InboxService).page()

    assert [(i["reason"], i["ticket"]["id"]) for i in page["stopped"]] == [
        ("agent failed (exit 1)", other)
    ]


async def test_untracking_a_green_pulls_checkout_keeps_other_inbox_items_available(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path
) -> None:
    services = app.state.services
    root = make_repo(tmp_path)
    await _green_pull(app, uow, root)
    asked = await services.get(TicketService).create(
        NewTicket(repository="other", title="Choose release date"), by="owner"
    )
    await services.get(TalkService).ask(asked.id, "Which date?", [], by="agent")
    assert await services.get(RepositoryService).untrack(root)

    inbox = services.get(InboxService)
    page = await inbox.page()
    assert page["mergeable"] == []
    assert [item["ticket"]["id"] for item in page["questions"]] == [asked.id]
    assert (await inbox.count())["count"] == page["count"] == 1
    assert await inbox.waiting_ticket_ids() == {asked.id}


@pytest.mark.parametrize(
    ("code", "kind", "diagnostic"),
    [(-1, "", "agent failed (exit 1)"), (SPAWN_FAILED_CODE, "start_failure", "token=[redacted]")],
)
async def test_run_failure_and_queue_refusal_share_one_restart_action(
    app: FastAPI, uow: UnitOfWork, code: int, kind: str, diagnostic: str
) -> None:
    services = app.state.services
    reason = "token=fixture" if kind else diagnostic
    ticket = await _refused_by_the_halt(app, uow, reason, exit_code=code)
    inbox = services.get(InboxService)
    if kind:
        assert (await inbox.count())["latest"] == f"{ticket} agent failed to start · {diagnostic}"
    await services.get(QueueService).write(
        {ticket: "no agent takes build"}, datetime.now(UTC), owner={ticket}
    )
    page = await inbox.page()
    [item] = page["stopped"]
    assert item["kind"] == kind
    assert (item["ticket"]["id"], item["reason"], item["note"]) == (
        ticket,
        "no agent takes build",
        diagnostic,
    )
    assert item["since"] is not None
    assert (await inbox.count())["count"] == page["count"] == 1


@pytest.mark.parametrize("age_days", [0, 31])
async def test_active_attempt_suppresses_an_obsolete_restart_action(
    app: FastAPI, uow: UnitOfWork, age_days: int
) -> None:
    services = app.state.services
    ticket = await _refused_by_the_halt(app, uow, "another attempt failed")
    now = datetime.now(UTC)
    await services.get(QueueService).write(
        {ticket: "not started: no agent takes build"}, now, owner={ticket}
    )
    async with uow() as session:
        await RunRepository(session).insert(
            a_run(
                int(ticket.removeprefix("CF-")),
                attempt=2,
                started_at=now - timedelta(days=age_days),
            )
        )
    inbox = services.get(InboxService)
    page = await inbox.page()
    assert page["stopped"] == []
    assert (await inbox.count())["count"] == page["count"] == 0
    assert await inbox.waiting_ticket_ids() == set()


async def test_question_tickets_are_resolved_in_one_query(
    app: FastAPI, connection: AsyncConnection
) -> None:
    services = app.state.services
    expected = {}
    for index in range(8):
        title = f"Delivery {index}"
        ticket = await services.get(TicketService).create(
            NewTicket(repository="sample", title=title), by="owner"
        )
        await services.get(TalkService).ask(ticket.id, "Choose a date", [], by="agent")
        expected[ticket.id] = title

    with recorded(connection) as statements:
        page = await services.get(InboxService).page()
    assert {i["ticket"]["id"]: i["ticket"]["title"] for i in page["questions"]} == expected
    reads = [s for s in statements if "FROM tickets " in s and "WHERE tickets.number " in s]
    assert len(reads) == 1


async def test_the_badge_reads_pending_captures_in_board_order_and_batches_their_titles(
    app: FastAPI, connection: AsyncConnection
) -> None:
    services = cast("Services", app.state.services)
    tickets = services.get(TicketService)
    screens = services.get(ScreensService)
    expected = []
    for rank in range(8, 0, -1):
        ticket = await tickets.create(
            NewTicket(repository="sample", title=f"Screen {rank}", rank=rank), by="owner"
        )
        await screens.record(ticket.id, "a1b2c3d4e5f6", ["light.png"], by="owner")
        if rank == 1:
            await tickets.archive(ticket.id, by="owner")
        else:
            expected.append(ticket.id)

    with recorded(connection) as queue:
        pending = await screens.waiting()
    assert [item.ticket for item in pending] == list(reversed(expected))
    assert len([s for s in queue if s.startswith(("SELECT", "WITH"))]) == 1
    with recorded(connection) as badge:
        waiting = await services.get(InboxService).waiting_ticket_ids()
    assert waiting == set(expected)
    assert not any("tickets.description" in s for s in badge)
    assert sum("FROM tickets " in s and "WHERE tickets.number " in s for s in badge) == 1


@pytest.mark.parametrize(
    "fields", [{"conflict": True}, {"merge_state": "BLOCKED"}, {"merge_state": "BEHIND"}]
)
async def test_passing_ci_does_not_offer_a_blocked_pull_for_merge(
    app: FastAPI, uow: UnitOfWork, tmp_path: Path, fields: dict[str, int | str]
) -> None:
    await _green_pull(app, uow, make_repo(tmp_path), fields)
    inbox = app.state.services.get(InboxService)
    assert (await inbox.page())["mergeable"] == []
    assert (await inbox.count())["count"] == 0

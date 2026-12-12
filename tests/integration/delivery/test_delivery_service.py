"""The delivery service over a real database, with a scripted gh and fake neighbours."""

import asyncio
import json
from collections.abc import Sequence
from datetime import timedelta
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr

from code_factory.checks.models import PullHead
from code_factory.delivery.adapters.gh import GhResult, GhRunner
from code_factory.delivery.adapters.trackers import TrackerPage
from code_factory.delivery.models import (
    DeliveryEvent,
    MergeRefusedError,
    NotReadyError,
    PullReading,
    Tracker,
    TrackerItem,
)
from code_factory.delivery.module import ChecksForge, GitForge
from code_factory.delivery.ports import Candidate, DeliveryPorts, Switches
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.service import DeliveryForge, DeliveryService
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine
from code_factory.platform.errors import ConflictError, UnavailableError
from code_factory.platform.process import ProcessResult
from code_factory.platform.services import Services
from code_factory.stages.models import Hold
from code_factory.tickets.models import IntakeLink, Ticket
from delivery_fakes import (
    AWS_KEY,
    START,
    TIP,
    URL,
    Clock,
    Fakes,
    Places,
    ScriptedGh,
    github_issues_page,
    pull_answer,
)


@pytest.fixture
def gh() -> ScriptedGh:
    return ScriptedGh()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def fakes(ticket: Ticket) -> Fakes:
    candidate = Candidate(
        id=ticket.id, repository="sample", title="Add x", branch="ticket/cf-1", column="build"
    )
    return Fakes(ticket=candidate)


@pytest.fixture
def ports(fakes: Fakes) -> DeliveryPorts:
    return DeliveryPorts(tickets=fakes, git=fakes, checks=fakes, places=Places(fakes), policy=fakes)


@pytest.fixture
def delivery(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh, clock: Clock
) -> DeliveryService:
    return DeliveryService(uow, ports, gh, clock=clock)


def _ready_to_ship(gh: ScriptedGh) -> None:
    gh.answer(("pr", "list"), [])
    gh.answer(("pr", "create"), URL + "\n")
    gh.answer(("pr", "view"), pull_answer())


async def test_spec_heads_are_neither_opened_nor_pushed_to_existing_pulls(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    ticket = fakes.ticket
    fakes.spec_heads.add((ticket.id, TIP))
    assert not (await delivery.ship(ticket.id)).shipped
    assert not gh.calls
    assert not fakes.pushed

    fakes.local_tip = "b" * 40
    assert (await delivery.ship(ticket.id)).shipped
    pull = await delivery.pull(ticket.id)
    assert pull is not None
    fakes.local_tip = "c" * 40
    fakes.spec_heads.add((ticket.id, fakes.local_tip))
    assert not await delivery.ship_added(pull, ticket)
    assert fakes.pushed == [("b" * 40, ticket.branch)]


@pytest.mark.parametrize("draft", [True, False])
async def test_a_finished_branch_is_pushed_by_id_and_its_pull_request_opened(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, draft: bool
) -> None:
    fakes.switches = fakes.switches.model_copy(update={"draft": draft})
    _ready_to_ship(gh)

    outcome = await delivery.ship(fakes.ticket.id)

    assert (outcome.shipped, outcome.url) == (True, URL)
    assert fakes.pushed == [(TIP, "ticket/cf-1")]
    create = next(call for call in gh.calls if call[:2] == ["pr", "create"])
    assert ("--draft" in create) == draft
    assert create[create.index("--title") + 1] == f"{fakes.ticket.id}: Add x"
    assert create[create.index("--base") + 1] == "main"
    pull = await delivery.pull(fakes.ticket.id)
    assert pull is not None
    assert (pull.url, pull.shipped_head, pull.ci) == (URL, TIP, "passed")
    kinds = [e.kind for e in (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]]
    assert kinds == ["ship_started", "ship_pushed", "pull_request"]


async def test_a_shipped_head_has_its_checks_queued(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)

    await delivery.ship(fakes.ticket.id)

    assert fakes.queued == [(fakes.ticket.id, TIP)]


async def test_commits_pushed_onto_a_shipped_pull_request_have_their_checks_queued(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    await delivery.ship(fakes.ticket.id)
    pull = await delivery.pull(fakes.ticket.id)
    assert pull is not None
    fakes.local_tip = "b" * 40

    assert await delivery.ship_added(pull, fakes.ticket)

    assert fakes.queued[-1] == (fakes.ticket.id, "b" * 40)


async def test_disabling_shipping_preserves_the_existing_pull_head(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    await delivery.ship(fakes.ticket.id)
    fakes.local_tip = "b" * 40
    fakes.switches = Switches(ship=False, merge_waits=True)

    report = await delivery.run_pass(("ship_added",))

    assert report.steps == {"ship_added": "0 pushed"}
    assert fakes.pushed == [(TIP, "ticket/cf-1")]
    assert fakes.queued == [(fakes.ticket.id, TIP)]


async def test_manual_landing_uses_the_recorded_owner_merge(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, uow: UnitOfWork, ports: DeliveryPorts
) -> None:
    services = Services()
    services.add(DeliveryService, delivery)
    services.add(DeliveryForge, DeliveryForge(uow, ports, gh))
    forge = GitForge(services)
    gh.answer(("pr", "view"), pull_answer() | {"number": 9})
    gh.answer(("pr", "merge"))
    ref = await forge.open_pull("sample", branch="ticket/cf-1", head=TIP, base="main", title="Fix")

    await forge.merge(fakes.ticket.id, ref, TIP)

    pull = await delivery.pull(fakes.ticket.id)
    assert pull is not None
    assert pull.state == "merged"
    events = (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]
    assert [(e.url, e.head) for e in events if e.kind == "merged_pull_request"] == [(URL, TIP)]


async def test_manual_landing_opens_a_pull_when_the_branch_has_none(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh
) -> None:
    gh.answer(("pr", "create"), URL + "\n")

    pull = await DeliveryForge(uow, ports, gh).open_pull(
        "sample", branch="ticket/cf-1", head=TIP, base="main", title="Fix"
    )

    assert (pull.number, pull.url) == (9, URL)
    assert gh.calls[-1][:6] == ["pr", "create", "--head", "ticket/cf-1", "--base", "main"]


async def test_landing_rejects_an_open_pull_to_another_base_before_adoption(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh
) -> None:
    gh.answer(("pr", "view"), pull_answer() | {"baseRefName": "release", "number": 9})
    forge = DeliveryForge(uow, ports, gh)
    with pytest.raises(ConflictError, match="does not target main"):
        await forge.open_pull("sample", branch="ticket/cf-1", head=TIP, base="main", title="Fix")
    assert len(gh.calls) == 1


async def test_manual_landing_refuses_a_retargeted_pull(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    gh.answer(("pr", "view"), pull_answer() | {"baseRefName": "release"})

    with pytest.raises(NotReadyError, match="default branch"):
        await delivery.land(fakes.ticket.id, URL, TIP)

    assert not any(call[:2] == ["pr", "merge"] for call in gh.calls)


async def test_manual_landing_keeps_a_moved_head_out_of_shipped_evidence(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    gh.answer(("pr", "view"), pull_answer(head="b" * 40))
    with pytest.raises(NotReadyError, match="no longer holds"):
        await delivery.land(fakes.ticket.id, URL, TIP)
    assert await delivery.pull(fakes.ticket.id) is None


async def test_a_shipped_ticket_is_not_shipped_again(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    await delivery.ship(fakes.ticket.id)

    again = await delivery.ship(fakes.ticket.id)

    assert not again.shipped
    assert sum(1 for call in gh.calls if call[:2] == ["pr", "create"]) == 1


async def test_an_open_pull_request_at_the_same_head_is_recorded_not_created(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    gh.answer(
        ("pr", "list"),
        [{"url": URL, "headRefOid": TIP, "baseRefName": "main", "isCrossRepository": False}],
    )
    gh.answer(("pr", "view"), pull_answer())

    outcome = await delivery.ship(fakes.ticket.id)

    assert (outcome.shipped, outcome.url) == (True, URL)
    assert fakes.pushed == []
    assert not any(call[:2] == ["pr", "create"] for call in gh.calls)


async def test_a_secret_in_a_commit_message_holds_the_ship(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    fakes.commit_messages.append(f"add the key {AWS_KEY}")
    _ready_to_ship(gh)

    outcome = await delivery.ship(fakes.ticket.id)

    assert not outcome.shipped
    assert outcome.reason.startswith("the screen held the push: a secret in commit message 1")
    assert AWS_KEY not in outcome.reason
    assert fakes.pushed == []
    events = (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]
    assert [(e.kind, e.retry_at) for e in events] == [("ship_failed", None)]


@pytest.mark.parametrize("failure", ["HTTP 502: Bad Gateway", "HTTP 429: Too Many Requests"])
async def test_a_transient_create_failure_retries_after_its_wait(
    failure: str, delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, clock: Clock
) -> None:
    _ready_to_ship(gh)
    gh.answer(("pr", "create"), failure, ok=False)

    first = await delivery.ship(fakes.ticket.id)
    clock.now = START + timedelta(seconds=4)
    waiting = await delivery.ship(fakes.ticket.id)
    gh.answer(("pr", "create"), URL + "\n")
    clock.now = START + timedelta(seconds=5)
    later = await delivery.ship(fakes.ticket.id)

    assert not first.shipped
    assert waiting.reason == "a failed ship of this head waits"
    assert later.shipped


async def test_the_owners_retry_ships_a_head_a_failure_holds(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    gh.answer(("pr", "create"), "GraphQL: Resource not accessible by integration", ok=False)
    failed = await delivery.ship(fakes.ticket.id)
    held = await delivery.ship(fakes.ticket.id)
    gh.answer(("pr", "create"), URL + "\n")

    retried = await delivery.ship(fakes.ticket.id, retry=True)

    events = (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]
    assert (failed.shipped, held.reason, retried.shipped) == (
        False,
        "a failed ship of this head waits",
        True,
    )
    assert "ship_failed" in [e.kind for e in events]


async def _shipped(delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh) -> None:
    _ready_to_ship(gh)
    await delivery.ship(fakes.ticket.id)


async def test_a_green_shipped_pull_request_merges_at_its_shipped_head(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    await _shipped(delivery, fakes, gh)
    gh.answer(("pr", "merge"), "")

    merged = await delivery.merge(fakes.ticket.id, by="owner")

    assert (merged.url, merged.head) == (URL, TIP)
    assert ["pr", "merge", URL, "--merge", "--match-head-commit", TIP] in gh.calls
    pull = await delivery.pull(fakes.ticket.id)
    assert pull is not None
    assert pull.state == "merged"


async def test_failed_checks_refuse_the_merge_without_calling_github(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    await _shipped(delivery, fakes, gh)
    fakes.checks_verdict = "failed"

    with pytest.raises(NotReadyError, match=f"the board's checks failed on {TIP}"):
        await delivery.merge(fakes.ticket.id)
    assert not any(call[:2] == ["pr", "merge"] for call in gh.calls)


async def test_a_live_head_past_the_shipped_one_is_not_merged(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    await _shipped(delivery, fakes, gh)
    gh.answer(("pr", "view"), pull_answer(head="b" * 40))

    with pytest.raises(NotReadyError, match="head moved"):
        await delivery.merge(fakes.ticket.id)
    assert not any(call[:2] == ["pr", "merge"] for call in gh.calls)


async def test_a_refused_merge_is_recorded_and_waits_before_the_next_try(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, clock: Clock
) -> None:
    await _shipped(delivery, fakes, gh)
    gh.answer(("pr", "merge"), "HTTP 503", ok=False)

    with pytest.raises(MergeRefusedError, match="GitHub refused the merge: HTTP 503"):
        await delivery.merge(fakes.ticket.id)
    clock.now = START + timedelta(seconds=2)
    gh.calls.clear()
    with pytest.raises(NotReadyError, match="waits before it is tried again"):
        await delivery.merge(fakes.ticket.id)
    assert not gh.calls

    events = (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]
    failed = [e for e in events if e.kind == "merge_failed"]
    assert [(e.head, e.retry_at) for e in failed] == [(TIP, START + timedelta(seconds=5))]


@pytest.mark.parametrize("previous_delay", [0, 45])
async def test_replacement_pull_has_its_own_merge_retry_budget(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, uow: UnitOfWork, previous_delay: int
) -> None:
    await _shipped(delivery, fakes, gh)
    async with uow() as session:
        await DeliveryRepository(session).record(
            DeliveryEvent(
                ticket_id=fakes.ticket.id,
                kind="merge_failed",
                url=URL + "0",
                head=TIP,
                at=START,
                retry_at=START + timedelta(seconds=previous_delay),
            )
        )
    gh.answer(("pr", "merge"), "HTTP 503", ok=False)
    with pytest.raises(MergeRefusedError, match="HTTP 503"):
        await delivery.merge(fakes.ticket.id)
    events = (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]
    assert [e.retry_at for e in events if e.kind == "merge_failed" and e.url == URL] == [
        START + timedelta(seconds=5)
    ]


async def test_the_pass_ships_and_merges_a_repository_that_does_not_wait(
    delivery: DeliveryService, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    gh.answer(("pr", "merge"), "")

    report = await delivery.run_pass()

    assert report.steps["ship_finished"] == "1 shipped"
    assert report.steps["merge_finished"] == "1 merged"


@pytest.mark.parametrize("reason", ["waits for review", "large change"])
async def test_a_policy_hold_keeps_automatic_delivery_from_merging(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, reason: str
) -> None:
    await _shipped(delivery, fakes, gh)
    fakes.hold = Hold(reason=reason, owner=True)

    assert await delivery.merge_finished() == []
    assert fakes.policy_checks == [(fakes.ticket.id, TIP)]
    assert delivery.owner_hold(fakes.ticket.id, TIP) == reason
    assert delivery.owner_hold(fakes.ticket.id, "different") == ""
    assert not any(call[:2] == ["pr", "merge"] for call in gh.calls)
    gh.answer(("pr", "merge"), "")

    assert (await delivery.merge(fakes.ticket.id, by="owner")).head == TIP
    assert delivery.owner_hold(fakes.ticket.id, TIP) == ""


async def test_a_repository_that_waits_for_the_owner_is_not_merged_by_the_pass(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    fakes.switches = Switches(ship=True, merge_waits=True)
    _ready_to_ship(gh)

    report = await delivery.run_pass()

    assert report.steps["merge_finished"] == "0 merged"
    assert not any(call[:2] == ["pr", "merge"] for call in gh.calls)


async def test_a_writers_issue_comes_in_once(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, clock: Clock
) -> None:
    fakes.switches = Switches(github_issues=True, github_label_required=True, github_label="intake")
    issue: dict[str, object] = {
        "url": "https://github.com/o/r/issues/4", "title": "Crash on save", "body": "It crashes.",
        "labels": {"nodes": [{"name": "intake"}, {"name": "bug"}, {"name": "P1"}]},
        "author": {"login": "dev"},
    }  # fmt: skip
    stranger = issue | {"url": "https://github.com/o/r/issues/5", "author": {"login": "x"}}
    external = issue | {"url": "https://github.com/o/elsewhere/issues/6"}
    gh.answer(("api", "graphql"), github_issues_page([issue, stranger, external]))
    gh.answer(("api", "repos/{owner}/{repo}/collaborators/dev/permission"), {"permission": "write"})
    gh.answer(("api", "repos/{owner}/{repo}/collaborators/x/permission"), {"permission": "read"})

    first = await delivery.poll_intake("sample")
    clock.now = START + timedelta(seconds=61)
    second = await delivery.poll_intake("sample")

    assert first == ["CF-901"]
    assert second == []
    made = fakes.created[0]
    assert (made.type, made.priority, made.source) == ("bug", "high", issue["url"])
    assert made.description.startswith("From https://github.com/o/r/issues/4")
    requests = [call for call in gh.calls if call[:2] == ["api", "graphql"]]
    assert len(requests) == 2
    assert all("labels[]=intake" in call for call in requests)


async def test_a_trackers_items_come_in_once_linked_to_the_parent_and_blocker_already_in(
    delivery: DeliveryService, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = "https://acme.atlassian.net/browse/"
    epic = TrackerItem(
        url=base + "S-1", title="Gift cards", body="", labels=[], kind="feature", priority="",
        due="",
    )  # fmt: skip
    child = epic.model_copy(
        update={"url": base + "S-2", "title": "Issue codes", "parent": base + "S-1",
                "blocked_by": [base + "S-1", base + "S-9"]}
    )  # fmt: skip
    fakes.switches = Switches(
        trackers=(Tracker(kind="jira", url="https://acme.atlassian.net", key=SecretStr("k")),)
    )

    async def read(_tracker: Tracker, _cursor: str) -> TrackerPage:
        return TrackerPage([epic, child], "")

    monkeypatch.setattr("code_factory.delivery.service.intake.read_tracker", read)

    first = await delivery.poll_intake("sample")

    assert first == ["CF-901", "CF-902"]
    made = fakes.created[1]
    assert made.source == base + "S-2"
    assert fakes.intake_links == [
        IntakeLink(base + "S-2", "blocked_by", base + "S-1"),
        IntakeLink(base + "S-2", "blocked_by", base + "S-9"),
        IntakeLink(base + "S-2", "parent", base + "S-1"),
    ]


async def test_the_forge_screen_holds_a_secret_push(
    uow: UnitOfWork, ports: DeliveryPorts, fakes: Fakes, gh: ScriptedGh
) -> None:
    fakes.commit_messages.append(f"key {AWS_KEY}")
    forge = DeliveryForge(uow, ports, gh)

    held = await forge.held("sample", "ticket/cf-1", "main", TIP)

    assert held is not None
    assert "secret" in held
    fakes.commit_messages.clear()
    assert await forge.held("sample", "ticket/cf-1", "main", TIP) is None


async def test_the_forge_posts_a_commit_status_through_the_statuses_api(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh
) -> None:
    gh.answer(("api",), "{}")
    forge = DeliveryForge(uow, ports, gh)

    posted = await forge.post_status("sample", TIP, "success", "code-factory/checks", "passed")

    assert posted is True
    assert gh.calls == [
        [
            "api", "--method", "POST", f"repos/{{owner}}/{{repo}}/statuses/{TIP}",
            "-f", "state=success", "-f", "context=code-factory/checks", "-f", "description=passed",
        ]
    ]  # fmt: skip


async def test_a_status_github_refuses_is_not_posted(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh
) -> None:
    gh.answer(("api",), "HTTP 422", ok=False)
    forge = DeliveryForge(uow, ports, gh)

    assert await forge.post_status("sample", TIP, "success", "c", "d") is False


async def test_a_status_for_something_other_than_a_commit_id_never_reaches_gh(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh
) -> None:
    forge = DeliveryForge(uow, ports, gh)

    for commit in ("main", "../pulls", TIP[:39], TIP.upper()):
        assert await forge.post_status("sample", commit, "success", "c", "d") is False
    assert gh.calls == []


async def test_the_checks_forge_reads_the_open_pull_requests_delivery_recorded(
    uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh, delivery: DeliveryService, fakes: Fakes
) -> None:
    _ready_to_ship(gh)
    await delivery.ship(fakes.ticket.id)
    services = Services()
    services.add(DeliveryService, delivery)
    services.add(DeliveryForge, DeliveryForge(uow, ports, gh))
    forge = ChecksForge(services)

    assert await forge.open_pull_heads("sample") == [
        PullHead(repository="sample", ticket_id=fakes.ticket.id, head=TIP)
    ]
    assert await forge.open_pull_heads("other") == []


@pytest.mark.parametrize(
    "scenario",
    [(URL, TIP, TIP), (URL, "b" * 40, ""), (URL + "0", TIP, "")],
    ids=["same-pull-and-head", "new-head", "different-pull"],
)
async def test_a_later_poll_recovers_only_the_recorded_shipped_pull_and_head(
    delivery: DeliveryService,
    fakes: Fakes,
    gh: ScriptedGh,
    scenario: tuple[str, str, str],
) -> None:
    live_url, live_head, shipped_head = scenario
    ticket = fakes.ticket
    gh.answer(("pr", "list"), [])
    gh.answer(("pr", "create"), URL + "\n")
    gh.answer(("pr", "view"), "temporarily unavailable", ok=False)

    assert (await delivery.ship(ticket.id)).shipped
    assert await delivery.pull(ticket.id) is None
    assert fakes.queued == [(ticket.id, TIP)]

    gh.answer(("pr", "list"), [{"headRefName": ticket.branch, "url": live_url}])
    gh.answer(("pr", "view"), pull_answer(head=live_head) | {"url": live_url})
    gh.answer(("pr", "merge"), "")
    report = await delivery.run_pass()

    pull = await delivery.pull(ticket.id)
    assert pull is not None
    assert (pull.url, pull.head, pull.shipped_head) == (live_url, live_head, shipped_head)
    merged = "1 merged" if shipped_head else "0 merged"
    assert report.steps["merge_finished"] == merged


async def test_refresh_recovers_an_existing_open_pull_without_a_saved_shipped_head(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, clock: Clock, uow: UnitOfWork
) -> None:
    _ready_to_ship(gh)
    ticket = fakes.ticket.id
    assert (await delivery.ship(ticket)).shipped
    async with uow() as session:
        await DeliveryRepository(session).set_shipped(ticket, "")
    clock.now += timedelta(minutes=1)

    assert await delivery.refresh_pulls() == 1

    pull = await delivery.pull(ticket)
    assert pull is not None
    assert pull.shipped_head == TIP


async def test_discovery_reports_only_persisted_pulls_and_retries(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, clock: Clock
) -> None:
    ticket = fakes.ticket
    gh.answer(("pr", "list"), [{"url": URL, "headRefName": ticket.branch}])
    gh.answer(("pr", "view"), pull_answer() | {"url": URL + "0"})

    first = await delivery.run_pass(("record_opened",))
    assert first.steps == {"record_opened": "0 recorded"}
    assert await delivery.pull(ticket.id) is None

    clock.now += timedelta(minutes=1)
    gh.answer(("pr", "view"), pull_answer())
    retry = await delivery.run_pass(("record_opened",))
    assert retry.steps == {"record_opened": "1 recorded"}
    pull = await delivery.pull(ticket.id)
    assert pull is not None
    assert pull.url == URL

    clock.now += timedelta(minutes=1)
    gh.calls.clear()
    other_url = URL + "1"
    gh.answer(("pr", "list"), [{"url": other_url, "headRefName": ticket.branch}])
    existing = await delivery.run_pass(("record_opened",))
    assert existing.steps == {"record_opened": "0 recorded"}
    assert await delivery.pull(ticket.id) == pull
    assert all(call[:2] != ["pr", "view"] for call in gh.calls)


@pytest.mark.parametrize("failure_at", ["list", "view"])
async def test_discovery_continues_after_unavailable_lookup(
    delivery: DeliveryService,
    fakes: Fakes,
    gh: ScriptedGh,
    monkeypatch: pytest.MonkeyPatch,
    failure_at: str,
) -> None:
    healthy = fakes.ticket
    first = healthy.model_copy(
        update={
            "branch": "other",
            "id": "CF-999",
            "repository": "offline" if failure_at == "list" else healthy.repository,
        }
    )
    other_url = URL + "0"
    gh.answer(
        ("pr", "list"),
        [
            {"url": other_url, "headRefName": first.branch},
            {"url": URL, "headRefName": healthy.branch},
        ],
    )
    gh.answer(("pr", "view", URL), pull_answer())
    original = gh.run_json
    failed = False

    async def lookup(root: Path, argv: Sequence[str]) -> object:
        nonlocal failed
        if not failed and argv[1] == failure_at:
            failed = True
            raise UnavailableError("lookup timed out")
        return await original(root, argv)

    monkeypatch.setattr(gh, "run_json", lookup)
    assert await delivery.record_opened([first, healthy]) == 1
    assert failed
    assert await delivery.pull(healthy.id) is not None


async def test_automatic_shipping_waits_for_configured_checks(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh
) -> None:
    _ready_to_ship(gh)
    ticket_id = fakes.ticket.id
    fakes.checks_verdict = "missing"
    waiting = await delivery.ship(ticket_id, automatic=True)
    assert not waiting.shipped
    assert waiting.reason == f"waiting for required checks on {TIP}"
    assert fakes.queued == [(ticket_id, TIP)]

    fakes.checks_verdict = "failed"
    failed = await delivery.ship(ticket_id, automatic=True)
    assert failed.reason == f"required checks failed on {TIP}"
    assert not gh.calls
    fakes.checks_configured = False
    assert (await delivery.ship(ticket_id, automatic=True)).shipped


@pytest.mark.parametrize("approved", ["", "b" * 40])
async def test_owner_cannot_submit_an_unseen_shipped_head(
    delivery: DeliveryService, fakes: Fakes, gh: ScriptedGh, approved: str
) -> None:
    _ready_to_ship(gh)
    assert (await delivery.ship(fakes.ticket.id)).shipped
    with pytest.raises(NotReadyError, match="approve its current commit"):
        await delivery.merge(fakes.ticket.id, by="owner:owner", expected_head=approved)
    assert not any(call[:2] == ["pr", "merge"] for call in gh.calls)


@pytest.mark.parametrize("outcome", ["stale", "merged", "lost-response", "pending-pipeline"])
async def test_gitlab_merge_records_only_the_confirmed_revision(
    outcome: str, delivery: DeliveryService, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "https://gitlab.com/team/project"
    url = origin + "/-/merge_requests/17"
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    requested: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            requested.append(json.loads(request.content)["sha"])
            if outcome == "stale":
                return httpx.Response(409)
            if outcome == "lost-response":
                raise httpx.ReadTimeout("merge response lost")
        head = "b" * 40 if requested and outcome == "stale" else TIP
        return httpx.Response(
            200,
            json={
                "iid": 17,
                "source_branch": fakes.ticket.branch,
                "target_branch": "main",
                "source_project_id": 1,
                "target_project_id": 1,
                "state": "merged" if requested and outcome != "stale" else "opened",
                "sha": head,
                "detailed_merge_status": "mergeable",
                "head_pipeline": {
                    "sha": head,
                    "status": "running" if outcome == "pending-pipeline" else "success",
                },
            },
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    )
    await delivery.record_reading(
        fakes.ticket.id,
        "sample",
        url,
        PullReading(state="open", base="main", head=TIP, ci="passed"),
        shipped_head=TIP,
    )
    if outcome == "pending-pipeline":
        with pytest.raises(NotReadyError, match=r"GitLab merge status: mergeable.*commit: pending"):
            await delivery.merge(fakes.ticket.id)
        assert requested == []
        return
    if outcome != "stale":
        result = await delivery.merge(fakes.ticket.id)
        assert (result.url, result.head) == (url, TIP)
        assert requested == [TIP]
        events = (await delivery.events([fakes.ticket.id]))[fakes.ticket.id]
        assert [(e.url, e.head) for e in events if e.kind == "merged_pull_request"] == [(url, TIP)]
        return
    with pytest.raises(
        MergeRefusedError, match="GitLab refused the merge: gitlab returned HTTP 409"
    ):
        await delivery.merge(fakes.ticket.id)
    assert requested == [TIP]
    events = await delivery.events([fakes.ticket.id])
    failed = events[fakes.ticket.id][-1]
    assert (failed.kind, failed.url, failed.head) == ("merge_failed", url, TIP)
    assert failed.retry_at is None  # The approved commit is stale.


@pytest.fixture
def forge(uow: UnitOfWork, ports: DeliveryPorts, gh: ScriptedGh) -> DeliveryForge:
    return DeliveryForge(uow, ports, gh)


def _cloud_review(gitlab: bool, branch: str) -> dict[str, object]:
    return (
        {
            "iid": 17,
            "source_branch": branch,
            "target_branch": "main",
            "sha": TIP,
            "state": "opened",
            "source_project_id": 1,
            "target_project_id": 1,
        }
        if gitlab
        else {
            "pullRequestId": 17,
            "sourceRefName": f"refs/heads/{branch}",
            "targetRefName": "refs/heads/main",
            "status": "active",
            "lastMergeSourceCommit": {"commitId": TIP},
        }
    )


@pytest.mark.parametrize("gitlab", [True, False], ids=["gitlab", "azure"])
async def test_cloud_shipping_landing_and_status_share_the_tracked_review(
    gitlab: bool,
    delivery: DeliveryService,
    fakes: Fakes,
    forge: DeliveryForge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = "https://gitlab.com/team/project" if gitlab else "https://dev.azure.com/o/p/_git/r"
    url = origin + ("/-/merge_requests/17" if gitlab else "/pullrequest/17")
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    branch = fakes.ticket.branch
    review = _cloud_review(gitlab, branch)
    creations = []
    statuses = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            if TIP in request.url.path:
                statuses.append(json.loads(request.content)["state"])
                return httpx.Response(200 if len(statuses) == 1 else 403, json={})
            creations.append(json.loads(request.content))
            return httpx.Response(201, json=review)
        if request.url.path.endswith("/17"):
            return httpx.Response(200, json=review)
        rows = [review] if creations else []
        return httpx.Response(200, json=rows if gitlab else {"value": rows})

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    )
    shipped = await delivery.ship(fakes.ticket.id)
    assert shipped.shipped
    assert shipped.url == url
    adopted = await forge.open_pull("sample", branch=branch, head=TIP, base="main", title="Land")
    assert (adopted.number, adopted.url) == (17, url)
    with pytest.raises(ConflictError, match="requested branch, target and head"):
        await forge.open_pull("sample", branch=branch, head="b" * 40, base="main", title="Land")
    assert await forge.post_status("sample", TIP, "success", "checks", "passed")
    assert not await forge.post_status("sample", TIP, "failure", "checks", "failed")
    assert statuses == ["success" if gitlab else "succeeded", "failed"]
    assert len(creations) == 1


async def test_azure_approved_policies_do_not_enable_automatic_completion(
    delivery: DeliveryService, fakes: Fakes, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "https://dev.azure.com/o/p/_git/repo"
    url = origin + "/pullrequest/17"
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        requests.append(request.url.path)
        if request.url.path.endswith("/evaluations"):
            return httpx.Response(
                200, json={"value": [{"configuration": {"isBlocking": True}, "status": "approved"}]}
            )
        return httpx.Response(
            200,
            json={
                "pullRequestId": 17,
                "sourceRefName": f"refs/heads/{fakes.ticket.branch}",
                "targetRefName": "refs/heads/main",
                "status": "active",
                "lastMergeSourceCommit": {"commitId": TIP},
                "mergeStatus": "succeeded",
                "repository": {"project": {"id": "project-id"}},
            },
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    )
    await delivery.record_reading(
        fakes.ticket.id,
        "sample",
        url,
        PullReading(state="open", base="main", head=TIP, ci="passed"),
        shipped_head=TIP,
    )
    clock.now += timedelta(minutes=2)
    assert await delivery.refresh_pulls() == 1
    assert (await delivery.pulls([fakes.ticket.id]))[fakes.ticket.id].ci == "pending"
    verdict = await delivery.why(fakes.ticket.id)
    assert not verdict.ready
    assert "Complete this PR in Azure Repos." in verdict.reason
    assert "required policies satisfied" in verdict.reason
    requests.clear()
    with pytest.raises(NotReadyError):
        await delivery.merge(fakes.ticket.id)
    assert requests == []
    events = (await delivery.events([fakes.ticket.id])).get(fakes.ticket.id, [])
    assert all(event.kind not in {"merge_started", "merged_pull_request"} for event in events)


@pytest.mark.parametrize(
    "origin",
    [
        "https://example.org/team/repo.git",
        "git@example.org:team/repo.git",
        "alice@example.org:team/repo.git",
        "alice@example.org:/srv/git/repo.git",
        "example.org:/srv/git/repo.git",
        "git@[2001:db8::1]:/srv/git/repo.git",
    ],
)
async def test_unsupported_host_never_dispatches_to_github(
    origin: str, forge: DeliveryForge, fakes: Fakes, gh: ScriptedGh, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    with pytest.raises(UnavailableError, match="unavailable for this Git origin"):
        await forge.open_pull("sample", branch="work", head=TIP, base="main", title="Land")
    assert gh.calls == []


@pytest.mark.parametrize("gitlab", [True, False], ids=["gitlab", "azure"])
async def test_discovery_persists_an_existing_cloud_review_once(
    gitlab: bool,
    delivery: DeliveryService,
    fakes: Fakes,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = "https://gitlab.com/team/project" if gitlab else "https://dev.azure.com/o/p/_git/r"
    url = origin + ("/-/merge_requests/17" if gitlab else "/pullrequest/17")
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    review = _cloud_review(gitlab, fakes.ticket.branch)
    reads = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path.endswith("/17"):
            reads.append(request.url.path)
            return httpx.Response(200, json=review)
        other = _cloud_review(gitlab, "unrelated")
        other["iid" if gitlab else "pullRequestId"] = 18
        rows = [other, review]
        return httpx.Response(200, json=rows if gitlab else {"value": rows})

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    )
    first = await delivery.run_pass(("record_opened",))
    assert first.steps == {"record_opened": "1 recorded"}
    pull = await delivery.pull(fakes.ticket.id)
    assert pull is not None
    assert (pull.url, pull.head) == (url, TIP)
    clock.now += timedelta(minutes=1)
    second = await delivery.run_pass(("record_opened",))
    assert second.steps == {"record_opened": "0 recorded"}
    assert len(reads) == 1


@pytest.mark.parametrize("gitlab", [True, False], ids=["gitlab", "azure"])
async def test_shipping_recovers_a_lost_create_response_without_republishing(
    gitlab: bool,
    delivery: DeliveryService,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    clock: Clock,
) -> None:
    await _recover_create(delivery, fakes, monkeypatch, clock, gitlab=gitlab, rate_limited=False)


@pytest.mark.parametrize("gitlab", [True, False], ids=["gitlab", "azure"])
async def test_shipping_retries_rate_limited_creation_after_backoff(
    gitlab: bool,
    delivery: DeliveryService,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    clock: Clock,
) -> None:
    await _recover_create(delivery, fakes, monkeypatch, clock, gitlab=gitlab, rate_limited=True)


async def _recover_create(  # noqa: PLR0913
    delivery: DeliveryService,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    clock: Clock,
    *,
    gitlab: bool,
    rate_limited: bool,
) -> None:
    origin = "https://gitlab.com/team/project" if gitlab else "https://dev.azure.com/o/p/_git/r"
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    ticket = fakes.ticket
    url = origin + ("/-/merge_requests/17" if gitlab else "/pullrequest/17")
    review = _cloud_review(gitlab, ticket.branch)
    creations = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            creations.append(request.url.path)
            if rate_limited:
                if len(creations) == 1:
                    return httpx.Response(429)
                return httpx.Response(201, json=review)
            raise httpx.ReadTimeout("response lost after creation")
        if request.url.path.endswith("/17"):
            return httpx.Response(200, json=review)
        rows = [review] if creations and not rate_limited else []
        return httpx.Response(200, json=rows if gitlab else {"value": rows})

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    )
    first = await delivery.ship(ticket.id)
    assert not first.shipped
    assert await delivery.pull(ticket.id) is None
    clock.now = START + timedelta(seconds=4)
    assert (await delivery.ship(ticket.id)).reason == "a failed ship of this head waits"
    clock.now = START + timedelta(seconds=5)
    recovered = await delivery.ship(ticket.id)
    assert recovered.shipped
    assert recovered.url == url
    pull = await delivery.pull(ticket.id)
    assert pull is not None
    assert (pull.url, pull.shipped_head) == (url, TIP)
    attempts = 2 if rate_limited else 1
    assert fakes.pushed == [(TIP, ticket.branch)] * attempts
    assert len(creations) == attempts


@pytest.mark.parametrize("changed", [False, True])
async def test_gitlab_repair_evidence_requires_the_same_failed_pipeline_after_reading_jobs(
    changed: bool, delivery: DeliveryService, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "https://gitlab.com/team/project"
    url = origin + "/-/merge_requests/17"
    monkeypatch.setattr(fakes, "remote_url", AsyncMock(return_value=origin))
    await delivery.record_reading(
        fakes.ticket.id,
        "sample",
        url,
        PullReading(state="open", head=TIP, ci="failed"),
        shipped_head=TIP,
    )
    paths = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/pipelines/9/jobs"):
            job = {
                "status": "failed",
                "allow_failure": False,
                "pipeline": {"id": 9, "sha": TIP},
                "name": "unit",
                "failure_reason": "script_failure",
            }
            return httpx.Response(
                200, json=[job, job | {"name": "advisory", "allow_failure": True}]
            )
        head = "b" * 40 if changed and len(paths) == 3 else TIP
        return httpx.Response(
            200,
            json=_cloud_review(True, fakes.ticket.branch)
            | {
                "sha": head,
                "head_pipeline": {"id": 9, "project_id": 1, "status": "failed", "sha": head},
            },
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond))
    )
    evidence = await delivery.failed_job_evidence(fakes.ticket.id, TIP)
    if changed:
        assert evidence is None
    else:
        assert evidence is not None
        assert "Failed job: unit (script_failure)" in evidence
        assert "advisory" not in evidence
    assert len(paths) == 3


async def test_two_factories_submit_one_create_and_one_merge(  # noqa: PLR0913
    *,
    uow: UnitOfWork,
    ports: DeliveryPorts,
    gh: ScriptedGh,
    fakes: Fakes,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(settings)
    alice = DeliveryService(uow, ports, gh, engine=engine)
    bob = DeliveryService(uow, ports, gh, engine=engine)
    forge = DeliveryForge(uow, ports, gh, engine=engine)
    ticket = fakes.ticket
    _ready_to_ship(gh)
    gh.answer(("pr", "merge"), "")
    run = gh.run
    entered, resume = asyncio.Event(), asyncio.Event()

    async def pause(root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        if list(argv[:2]) in (["pr", "create"], ["pr", "merge"]):
            entered.set()
            await resume.wait()
        return await run(root, argv, stdin)

    monkeypatch.setattr(gh, "run", pause)
    try:
        async with asyncio.timeout(10), asyncio.TaskGroup() as group:
            group.create_task(alice.ship(ticket.id))
            await entered.wait()
            with pytest.raises(UnavailableError, match="another Factory"):
                await bob.ship(ticket.id)
            with pytest.raises(UnavailableError, match="another Factory"):
                await forge.open_pull(
                    ticket.repository, branch=ticket.branch, head=TIP, base="main", title="Land"
                )
            resume.set()
        assert not (await bob.ship(ticket.id)).shipped
        entered.clear()
        resume.clear()
        async with asyncio.timeout(10), asyncio.TaskGroup() as group:
            group.create_task(alice.merge(ticket.id, by="owner"))
            await entered.wait()
            with pytest.raises(UnavailableError, match="another Factory"):
                await bob.merge(ticket.id, by="owner")
            resume.set()
        for action in ("create", "merge"):
            assert sum(call[:2] == ["pr", action] for call in gh.calls) == 1
    finally:
        await engine.dispose()


async def test_github_create_timeout_waits_then_adopts_the_published_pull(
    delivery: DeliveryService,
    fakes: Fakes,
    gh: ScriptedGh,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ready_to_ship(gh)
    run = gh.run

    async def lose_reply(root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        result = await run(root, argv, stdin)
        if list(argv[:2]) == ["pr", "create"]:
            gh.answer(
                ("pr", "list"),
                [
                    {
                        "url": URL,
                        "headRefOid": TIP,
                        "baseRefName": "main",
                        "isCrossRepository": False,
                    }
                ],
            )
            return await GhRunner.run(gh, root, argv, stdin)
        return result

    timeout = AsyncMock(return_value=ProcessResult(None, b"", b"", timed_out=True))
    monkeypatch.setattr("code_factory.delivery.adapters.gh.run_process", timeout)
    monkeypatch.setattr(gh, "run", lose_reply)
    ticket = fakes.ticket
    assert not (await delivery.ship(ticket.id)).shipped
    clock.now = START + timedelta(seconds=4)
    assert (await delivery.ship(ticket.id)).reason == "a failed ship of this head waits"
    clock.now = START + timedelta(seconds=5)
    recovered = await delivery.ship(ticket.id)
    assert (recovered.shipped, recovered.url) == (True, URL)
    assert fakes.pushed == [(TIP, ticket.branch)]
    assert sum(call[:2] == ["pr", "create"] for call in gh.calls) == 1

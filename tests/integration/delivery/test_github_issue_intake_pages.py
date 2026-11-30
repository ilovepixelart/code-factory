"""GitHub intake uses one durable, independent page per tracked repository and poll."""

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import override

import pytest

from code_factory.delivery.adapters.gh import GhResult
from code_factory.delivery.ports import Candidate, DeliveryPorts, Switches
from code_factory.delivery.service import DeliveryService
from code_factory.platform.db import UnitOfWork
from delivery_fakes import Clock, Fakes, Places, ScriptedGh, github_issues_page

BUSY = "busy"
SMALL = "small"
WRITER_PERMISSION = ("api", "repos/{owner}/{repo}/collaborators/dev/permission")


def _issue(repository: str, number: int) -> dict[str, object]:
    return {
        "url": f"https://github.com/o/{repository}/issues/{number}",
        "title": f"Issue {number}",
        "body": "",
        "labels": {"nodes": []},
        "author": {"login": "dev"},
    }


class _Repositories(Fakes):
    @override
    async def remote_url(self, repository: str) -> str:
        return f"https://github.com/o/{repository}.git"


class _Places(Places):
    @override
    async def names(self) -> list[str]:
        return [BUSY, SMALL]

    @override
    async def root(self, repository: str) -> Path:
        return Path("/nonexistent") / repository


class _Pages(ScriptedGh):
    def __init__(self) -> None:
        super().__init__()
        self.pages: dict[tuple[str, str], object] = {}
        self.requests: list[tuple[str, str]] = []
        self.answer(WRITER_PERMISSION, {"permission": "write"})

    @override
    async def run(self, root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        if list(argv[:2]) == ["api", "graphql"]:
            cursor_arg = next((arg for arg in argv if arg.startswith("cursor=")), "")
            if cursor_arg:
                assert argv[argv.index(cursor_arg) - 1] == "-f"
            assert "size=100" in argv
            query = next(arg for arg in argv if arg.startswith("query="))
            assert "CREATED_AT" in query
            assert "ASC" in query
            request = (root.name, cursor_arg.removeprefix("cursor="))
            self.requests.append(request)
            self.answer(("api", "graphql"), self.pages[request])
        return await super().run(root, argv, stdin)


@pytest.fixture
def trial() -> tuple[DeliveryPorts, Fakes, _Pages, Clock]:
    fakes = _Repositories(
        ticket=Candidate(id="CF-1", repository=BUSY, title="", branch="", column="spec"),
        switches=Switches(github_issues=True),
    )
    ports = DeliveryPorts(
        tickets=fakes, git=fakes, checks=fakes, places=_Places(fakes), policy=fakes
    )
    return ports, fakes, _Pages(), Clock()


async def test_a_busy_repository_resumes_after_restart_without_starving_other_repositories(
    uow: UnitOfWork, trial: tuple[DeliveryPorts, Fakes, _Pages, Clock]
) -> None:
    ports, fakes, gh, clock = trial
    gh.pages.update(
        {
            (BUSY, ""): github_issues_page(
                [_issue(BUSY, i) for i in range(1, 101)], cursor="opaque-next="
            ),
            (BUSY, "opaque-next="): github_issues_page([_issue(BUSY, 101)]),
            (SMALL, ""): github_issues_page([_issue(SMALL, 1)]),
        }
    )
    delivery = DeliveryService(uow, ports, gh, clock=clock)

    assert len(await delivery.poll_intake()) == 101
    assert [item.source for item in fakes.created if item.repository == SMALL] == [
        "https://github.com/o/small/issues/1"
    ]

    clock.now += timedelta(seconds=61)
    restarted = DeliveryService(uow, ports, gh, clock=clock)
    assert len(await restarted.poll_intake()) == 1
    assert fakes.created[-1].source == "https://github.com/o/busy/issues/101"

    clock.now += timedelta(seconds=61)
    assert await restarted.poll_intake() == []
    clock.now += timedelta(seconds=61)
    assert await restarted.poll_intake() == []
    assert [item.source for item in fakes.created if item.repository == BUSY] == [
        f"https://github.com/o/busy/issues/{number}" for number in range(1, 102)
    ]
    assert [cursor for repo, cursor in gh.requests if repo == BUSY] == [
        "",
        "opaque-next=",
        "",
        "opaque-next=",
    ]
    assert [cursor for repo, cursor in gh.requests if repo == SMALL] == [""] * 4


async def test_a_repository_imports_while_another_repository_page_is_stalled(
    uow: UnitOfWork,
    trial: tuple[DeliveryPorts, Fakes, _Pages, Clock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ports, fakes, gh, clock = trial
    gh.pages[(BUSY, "")] = github_issues_page([_issue(BUSY, 1)])
    gh.pages[(SMALL, "")] = github_issues_page([_issue(SMALL, 2)])
    delivery = DeliveryService(uow, ports, gh, clock=clock)
    waiting, released, small_done = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original_run, original_intake = gh.run, delivery._intake_one

    async def stall(root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        if root.name == BUSY and list(argv[:2]) == ["api", "graphql"]:
            waiting.set()
            await released.wait()
        return await original_run(root, argv, stdin)

    async def observe(repository: str) -> list[str]:
        made = await original_intake(repository)
        if repository == SMALL:
            assert len(made) == 1
            small_done.set()
        return made

    monkeypatch.setattr(gh, "run", stall)
    monkeypatch.setattr(delivery, "_intake_one", observe)
    polling = asyncio.create_task(delivery.poll_intake())
    try:
        async with asyncio.timeout(5):
            await waiting.wait()
            await small_done.wait()
        assert [item.repository for item in fakes.created] == [SMALL]
        assert not polling.done()
    finally:
        released.set()
        imported = await polling

    assert len(imported) == 2


async def test_a_graphql_error_does_not_advance_a_persisted_issue_page(
    uow: UnitOfWork, trial: tuple[DeliveryPorts, Fakes, _Pages, Clock]
) -> None:
    ports, fakes, gh, clock = trial
    gh.pages[(BUSY, "")] = github_issues_page([_issue(BUSY, 1)], cursor="more")
    gh.pages[(BUSY, "more")] = {"errors": [{"message": "A temporary GitHub failure"}]}
    delivery = DeliveryService(uow, ports, gh, clock=clock)

    assert len(await delivery.poll_intake(BUSY)) == 1
    clock.now += timedelta(seconds=61)
    assert await delivery.poll_intake(BUSY) == []

    gh.pages[(BUSY, "more")] = github_issues_page([_issue(BUSY, 2)])
    clock.now += timedelta(seconds=61)
    assert len(await DeliveryService(uow, ports, gh, clock=clock).poll_intake(BUSY)) == 1
    assert gh.requests == [(BUSY, ""), (BUSY, "more"), (BUSY, "more")]
    assert fakes.created[-1].source == "https://github.com/o/busy/issues/2"


async def test_changing_the_required_label_starts_a_separate_issue_traversal(
    uow: UnitOfWork, trial: tuple[DeliveryPorts, Fakes, _Pages, Clock]
) -> None:
    ports, fakes, gh, clock = trial
    gh.pages[(BUSY, "")] = github_issues_page([], cursor="first-label-cursor")
    fakes.switches = Switches(github_issues=True, github_label_required=True, github_label="review")
    delivery = DeliveryService(uow, ports, gh, clock=clock)
    assert await delivery.poll_intake(BUSY) == []

    clock.now += timedelta(seconds=61)
    fakes.switches = Switches(github_issues=True, github_label_required=True, github_label="build")
    gh.pages[(BUSY, "")] = github_issues_page([_issue(BUSY, 42)])
    assert len(await delivery.poll_intake(BUSY)) == 1

    queries = [call for call in gh.calls if call[:2] == ["api", "graphql"]]
    assert gh.requests == [(BUSY, ""), (BUSY, "")]
    assert "labels[]=review" in queries[0]
    assert "labels[]=build" in queries[1]

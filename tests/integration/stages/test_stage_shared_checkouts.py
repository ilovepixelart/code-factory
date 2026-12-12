"""Stage evidence belongs to the installation that can actually observe the checkout."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from anyio import Path as AsyncPath
from sqlalchemy.ext.asyncio import AsyncConnection

from app_lifespan import IDLE_MODULES, running_lifespan
from code_factory.app import create_app
from code_factory.git.service import GitService
from code_factory.platform.config import Settings
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.stages.service import StageService
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from git_support import commit, git, make_repo
from isolated_sessions import isolated_sessions
from ticket_values import OWNER


@pytest.fixture
async def factories(
    settings: Settings, connection: AsyncConnection, tmp_path: Path
) -> AsyncIterator[tuple[Services, Services]]:
    """Two named installations sharing the same transaction and no local state."""

    def installation(name: str) -> Settings:
        return settings.model_copy(update={"factory_id": name, "state_dir": tmp_path / name})

    sessions = isolated_sessions(connection)
    alice = create_app(installation("alice"), sessions, modules=IDLE_MODULES)
    bob = create_app(installation("bob"), sessions, modules=IDLE_MODULES)
    async with running_lifespan(alice), running_lifespan(bob):
        assert isinstance(alice.state.services, Services)
        assert isinstance(bob.state.services, Services)
        yield alice.state.services, bob.state.services


@pytest.mark.parametrize("explicit", [False, True], ids=["background", "named"])
async def test_peer_refresh_preserves_the_untracked_branch_and_reads_its_own_checkout(
    factories: tuple[Services, Services], tmp_path: Path, *, explicit: bool
) -> None:
    alice, bob = factories
    root = make_repo(tmp_path, "alpha")
    await alice.get(RepositoryService).track(root)
    await bob.get(RepositoryService).track(make_repo(tmp_path, "beta"))
    tickets = alice.get(TicketService)
    made = await tickets.create(NewTicket(repository="alpha", title="Add sum"), by=OWNER)
    ticket = await tickets.set_branch(made.id, "feat/sum", by=OWNER)
    local = await bob.get(TicketService).create(NewTicket(repository="beta", title="Log"), by=OWNER)
    git(root, "switch", "-c", ticket.branch)
    head = commit(root, "Add sum", **{"sum.py": "def add(a, b): return a + b\n"})
    owner = alice.get(StageService)
    peer = bob.get(StageService)
    await owner.observe([ticket.id])
    before = await owner.assess(ticket.id)
    assert before.head == head

    report = await peer.observe([ticket.id, local.id] if explicit else None)

    assert await owner.assess(ticket.id) == before
    assert (await peer.assess(local.id)).facts_known
    assert (report.observed, report.unknown) == (1, 0)


async def test_a_tracked_checkout_that_disappears_still_loses_trust(
    factories: tuple[Services, Services], tmp_path: Path
) -> None:
    alice, _ = factories
    root = make_repo(tmp_path)
    await alice.get(RepositoryService).track(root)
    ticket = await alice.get(TicketService).create(
        NewTicket(repository="sample", title="Log"), by=OWNER
    )
    stages = alice.get(StageService)
    await stages.observe()
    assert (await stages.assess(ticket.id)).facts_known

    await AsyncPath(root).rename(tmp_path / "moved")
    report = await stages.observe()

    assert report.unknown == 1
    assert (await stages.assess(ticket.id)).git_unreadable


async def test_stale_clone_cannot_reverse_the_primary_worktrees_commit(
    factories: tuple[Services, Services], tmp_path: Path
) -> None:
    alice, bob = factories
    root = make_repo(tmp_path / "alice")
    clone = tmp_path / "bob" / "sample"
    git(tmp_path, "clone", str(root), str(clone))
    await alice.get(RepositoryService).track(root)
    await bob.get(RepositoryService).track(clone)
    ticket = await alice.get(TicketService).create(
        NewTicket(repository="sample", title="Log"), by=OWNER
    )
    tree = await alice.get(GitService).start_worktree("sample", ticket.id, owner_by_hand=True)
    head = commit(Path(tree.path), "Log the result", **{"log.txt": "done\n"})
    await alice.get(StageService).observe([ticket.id])
    peer = bob.get(StageService)
    assert (await peer.assess(ticket.id)).head == head

    report = await peer.observe([ticket.id])

    assert (report.observed, report.unknown, report.changes) == (0, 0, [])
    assert (await peer.assess(ticket.id)).head == head

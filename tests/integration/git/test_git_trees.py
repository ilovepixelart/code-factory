"""Run clones and hand worktrees: start, validation against planted redirects, removal."""

from pathlib import Path
from typing import cast

import anyio
import pytest
from fastapi import FastAPI

from code_factory.git.adapters.runner import GitRunner
from code_factory.git.adapters.trees import branch_setup_hint
from code_factory.git.models import (
    CheckoutBlockedError,
    HookOutcome,
    Refused,
    SetupFailedError,
    TreeKind,
    TreeRecord,
    TreeRedirectedError,
)
from code_factory.git.repository import GitStore
from code_factory.git.service import GitService
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    StaleDispatchError,
    UnavailableError,
)
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from git_support import Fakes, commit, git, make_repo, make_service, ticket_ref, write


def tree_of(root: Path, name: str = "CF-1") -> Path:
    return root / ".code-factory/worktrees" / name


async def test_start_refuses_a_ticket_from_another_tracked_checkout(
    app: FastAPI, root: Path
) -> None:
    services = cast("Services", app.state.services)
    repositories = services.get(RepositoryService)
    await repositories.track(root)
    other = await repositories.track(make_repo(root.parent, "other"))
    tickets = services.get(TicketService)
    ticket = await tickets.create(NewTicket(repository=other.name, title="Other"), by="alex")
    worktrees = services.get(GitService)

    with pytest.raises(NotFoundError, match="no such ticket"):
        await worktrees.start_worktree(root.name, ticket.id, owner_by_hand=True)

    assert not tree_of(root, ticket.id).exists()
    assert (await tickets.get(ticket.id)).branch == ""


async def test_save_and_land_refuse_a_legacy_tree_in_the_wrong_checkout(
    app: FastAPI, root: Path, service: GitService, fakes: Fakes
) -> None:
    services = cast("Services", app.state.services)
    repositories = services.get(RepositoryService)
    await repositories.track(root)
    other = await repositories.track(make_repo(root.parent, "other"))
    ticket = await services.get(TicketService).create(
        NewTicket(repository=other.name, title="Other"), by="alex"
    )
    fakes.tickets[ticket.id] = ticket_ref(ticket.id)
    await service.start_worktree(root.name, ticket.id, owner_by_hand=True)
    tree = tree_of(root, ticket.id)
    before = git(tree, "rev-parse", "HEAD")
    write(tree, "draft.txt", "Unfinished work\n")
    worktrees = services.get(GitService)

    with pytest.raises(NotFoundError, match="no such ticket"):
        await worktrees.save_work(root.name, ticket.id)
    assert await worktrees.land(root.name, ticket.id) == Refused(why="no such ticket")

    assert git(tree, "rev-parse", "HEAD") == before
    assert git(tree, "status", "--short") == "?? draft.txt"


async def test_start_ignores_a_foreign_blockers_branch_with_the_same_name(
    app: FastAPI, root: Path
) -> None:
    services = cast("Services", app.state.services)
    repositories = services.get(RepositoryService)
    await repositories.track(root)
    other = await repositories.track(make_repo(root.parent, "other"))
    tickets = services.get(TicketService)
    blocker = await tickets.create(NewTicket(repository=other.name, title="Blocker"), by="alex")
    branch = "shared-name"
    await tickets.set_branch(blocker.id, branch, by="alex")
    git(root, "checkout", "-q", "-b", branch)
    commit(root, "Unrelated local branch", **{"unrelated.txt": "Unrelated\n"})
    git(root, "checkout", "-q", "main")
    child = await tickets.create(
        NewTicket(repository=root.name, title="Dependent ticket", blocked_by=[blocker.id]),
        by="alex",
    )

    info = await services.get(GitService).start_worktree(root.name, child.id, owner_by_hand=True)

    assert git(Path(info.path), "rev-parse", "HEAD") == git(root, "rev-parse", "origin/main")
    assert (await tickets.get(child.id)).branch == f"ticket/{child.id.lower()}"


async def test_start_cuts_a_clone_from_origin_default_records_the_branch_and_the_row(
    service: GitService, root: Path, fakes: Fakes
) -> None:
    info = await service.start_worktree("sample", "CF-1")
    tree = tree_of(root)
    assert (info.kind, info.branch, info.path) == (TreeKind.CLONE, "ticket/cf-1", str(tree))
    assert git(tree, "rev-parse", "--abbrev-ref", "HEAD") == "ticket/cf-1"
    assert git(tree, "config", "--get", "branch.ticket/cf-1.remote", check=False) == ""
    assert git(tree, "rev-parse", "HEAD") == git(root, "rev-parse", "origin/main")
    assert fakes.tickets["CF-1"].branch == "ticket/cf-1"
    assert (await service.list_trees("sample"))[0].name == "CF-1"
    assert ".code-factory/worktrees/" in (root / ".git/info/exclude").read_text()
    assert (await service.validate_tree("sample", "CF-1")).is_clone


async def test_ticket_clone_accepts_a_shallow_local_default_branch(
    service: GitService, root: Path
) -> None:
    git(root, "remote", "remove", "origin")
    head = commit(root, "Local snapshot")
    (root / ".git/shallow").write_text(head + "\n")

    info = await service.start_worktree(root.name, "CF-1")
    tree = Path(info.path)
    assert git(tree, "rev-parse", "--is-shallow-repository") == "true"
    assert git(tree, "branch", "--show-current") == "ticket/cf-1"
    assert git(tree, "rev-parse", "HEAD") == head
    assert git(tree, "remote") == ""


async def test_start_again_returns_the_same_tree(service: GitService) -> None:
    first = await service.start_worktree("sample", "CF-1")
    again = await service.start_worktree("sample", "CF-1")
    assert again == first.model_copy(update={"made": False})


async def test_only_the_start_that_makes_the_tree_says_it_made_it(service: GitService) -> None:
    first = await service.start_worktree("sample", "CF-1")
    again = await service.start_worktree("sample", "CF-1")
    assert (first.made, again.made) == (True, False)


async def test_a_stacked_ticket_is_cut_from_its_parents_branch(
    service: GitService, root: Path, fakes: Fakes
) -> None:
    git(root, "checkout", "-q", "-b", "ticket/cf-9")
    parent_tip = commit(root, "Parent work", **{"p.txt": "p\n"})
    git(root, "checkout", "-q", "main")
    fakes.parent = "ticket/cf-9"
    await service.start_worktree("sample", "CF-1")
    assert git(tree_of(root), "rev-parse", "HEAD") == parent_tip


async def test_an_attempt_is_cut_from_the_ticket_branch_when_it_exists(
    service: GitService, root: Path, fakes: Fakes
) -> None:
    git(root, "checkout", "-q", "-b", "ticket/cf-1")
    tip = commit(root, "Work", **{"w.txt": "w\n"})
    git(root, "checkout", "-q", "main")
    fakes.tickets["CF-1"] = ticket_ref(branch="ticket/cf-1")
    info = await service.start_worktree("sample", "CF-1", attempt=2)
    assert (info.name, info.branch) == ("CF-1-2", "ticket/cf-1-attempt-2")
    assert git(tree_of(root, "CF-1-2"), "rev-parse", "HEAD") == tip


async def test_a_repository_with_no_commits_is_refused(
    tmp_path: Path, uow: UnitOfWork, fakes: Fakes
) -> None:
    from git_support import make_service  # noqa: PLC0415

    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")
    fakes.roots["empty"] = empty
    service = make_service(uow, fakes)
    with pytest.raises(BadRequestError, match="no commits yet"):
        await service.start_worktree("empty", "CF-1")


async def test_a_repository_with_no_info_folder_still_gets_the_exclude_line(
    tmp_path: Path,
    uow: UnitOfWork,
    fakes: Fakes,
) -> None:
    from git_support import make_service  # noqa: PLC0415

    root = make_repo(tmp_path, "bare-info")
    import shutil  # noqa: PLC0415

    shutil.rmtree(root / ".git/info")
    fakes.roots["bare-info"] = root
    await make_service(uow, fakes).start_worktree("bare-info", "CF-1")
    assert ".code-factory/worktrees/" in (root / ".git/info/exclude").read_text()


async def test_a_failed_setup_removes_the_tree_and_the_row(
    service: GitService, root: Path, fakes: Fakes
) -> None:
    fakes.setup = HookOutcome(code=3, log=root / "setup.log")
    with pytest.raises(SetupFailedError, match="setup failed with exit code 3; see"):
        await service.start_worktree("sample", "CF-1")
    assert not tree_of(root).exists()
    assert await service.list_trees("sample") == []
    fakes.setup = HookOutcome(code=None, limit_s=340)
    with pytest.raises(
        UnavailableError, match=r"did not finish in time .*setup_timeout=340s"
    ) as error:
        await service.start_worktree("sample", "CF-1")
    assert "existing ticket branch" in str(error.value)


async def test_a_by_hand_worktree_is_linked_and_a_run_start_refuses_it(
    service: GitService, root: Path
) -> None:
    info = await service.start_worktree("sample", "CF-1", owner_by_hand=True)
    assert info.kind is TreeKind.WORKTREE
    assert "gitdir:" in (tree_of(root) / ".git").read_text()
    assert (await service.validate_tree("sample", "CF-1")).is_clone is False
    with pytest.raises(CheckoutBlockedError, match="linked worktree of the main repository"):
        await service.start_worktree("sample", "CF-1")


async def test_protected_paths_are_four_for_a_clone_and_seven_for_a_worktree(
    service: GitService, fakes: Fakes
) -> None:
    fakes.tickets["CF-2"] = ticket_ref("CF-2")
    await service.start_worktree("sample", "CF-1")
    await service.start_worktree("sample", "CF-2", owner_by_hand=True)
    assert len(await service.protected_paths("sample", "CF-1")) == 4
    assert len(await service.protected_paths("sample", "CF-2")) == 7


@pytest.fixture
async def clone(service: GitService, root: Path) -> Path:
    await service.start_worktree("sample", "CF-1")
    return tree_of(root)


async def refused(service: GitService) -> None:
    with pytest.raises(TreeRedirectedError):
        await service.validate_tree("sample", "CF-1")


async def test_a_planted_alternates_file_is_refused(service: GitService, clone: Path) -> None:
    (clone / ".git/objects/info/alternates").write_text("/somewhere/objects\n")
    await refused(service)


async def test_a_planted_commondir_is_refused(service: GitService, clone: Path) -> None:
    (clone / ".git/commondir").write_text("../elsewhere\n")
    await refused(service)
    (invalid,) = await service.list_trees("sample")
    assert not invalid.valid
    assert "no longer points" in invalid.orphan
    assert invalid.ticket_id == "CF-1"


async def test_a_swapped_token_is_refused(service: GitService, clone: Path) -> None:
    (clone / ".git/code-factory-clone").write_text("f" * 32 + "\n")
    await refused(service)


async def test_a_git_folder_replaced_by_a_link_is_refused(
    service: GitService, clone: Path, root: Path
) -> None:
    import shutil  # noqa: PLC0415

    shutil.rmtree(clone / ".git")
    (clone / ".git").symlink_to(root / ".git")
    await refused(service)


async def test_a_nested_git_folder_is_refused_for_a_path_inside_the_tree(
    service: GitService, clone: Path
) -> None:
    (clone / "sub").mkdir()
    git(clone / "sub", "init", "-q")
    with pytest.raises(TreeRedirectedError):
        await service.head_of(clone / "sub")


@pytest.mark.usefixtures("clone")
async def test_a_clone_without_its_row_is_never_trusted(
    service: GitService,
    uow: UnitOfWork,
) -> None:
    async with uow() as session:
        await GitStore(session).remove_tree("sample", "CF-1")
    with pytest.raises(NotFoundError):
        await service.validate_tree("sample", "CF-1")
    listed = await service.list_trees("sample")
    assert [(t.name, t.valid) for t in listed] == [("CF-1", False)]


async def test_a_by_hand_start_over_a_folder_with_no_row_refuses_and_keeps_the_folder(
    service: GitService, root: Path
) -> None:
    folder = tree_of(root)
    folder.mkdir(parents=True)
    (folder / "precious.txt").write_text("mine\n")
    with pytest.raises(CheckoutBlockedError, match=r"CF-1 .*no record.*preserve the entire folder"):
        await service.start_worktree("sample", "CF-1", owner_by_hand=True)
    assert (folder / "precious.txt").read_text() == "mine\n"


async def test_a_run_start_over_a_planted_repository_runs_none_of_its_commands(
    service: GitService, root: Path, fakes: Fakes
) -> None:
    fakes.tickets["CF-2"] = ticket_ref("CF-2")
    folder = tree_of(root, "CF-2")
    folder.mkdir(parents=True)
    git(folder, "init", "-q")
    marker = root.parent / "smudge-ran"
    git(folder, "config", "filter.x.smudge", f"touch {marker}; cat")
    (folder / ".git/info/attributes").write_text("* filter=x\n")
    with pytest.raises(ConflictError, match="no record"):
        await service.start_worktree("sample", "CF-2")
    assert not marker.exists()
    assert (folder / ".git").is_dir()


async def test_an_fsmonitor_in_a_clone_does_not_run_under_the_boards_git(
    service: GitService, clone: Path
) -> None:
    git(clone, "config", "core.fsmonitor", f"touch {clone}/fsmonitor-ran")
    await service.tree_name(clone)
    assert not (clone / "fsmonitor-ran").exists()


async def test_remove_tree_trashes_then_deletes_and_drops_the_row(
    service: GitService, clone: Path, root: Path
) -> None:
    await service.remove_tree("sample", "CF-1")
    assert not await anyio.Path(clone).exists()
    assert await service.list_trees("sample") == []
    assert list((root / ".git/code-factory-trash").iterdir()) == []


async def test_empty_trash_deletes_what_a_stop_left(service: GitService, root: Path) -> None:
    trash = root / ".git/code-factory-trash/CF-9.abc"
    write(trash, "x/y.txt", "left\n")
    assert await service.empty_trash("sample") == []
    assert not trash.exists()


@pytest.mark.usefixtures("clone")
async def test_a_tree_reached_through_a_link_or_outside_the_folder_is_refused(
    service: GitService,
    root: Path,
    tmp_path: Path,
    uow: UnitOfWork,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    write(outside, "keep.txt", "k\n")
    record = TreeRecord(
        repository="sample",
        name="CF-7",
        kind=TreeKind.CLONE,
        ticket_id="CF-7",
        attempt=0,
        branch="b",
        path=str(outside),
        token="a" * 32,
    )
    async with uow() as session:
        await GitStore(session).add_tree(record)
    with pytest.raises(ConflictError, match="is not directly in"):
        await service.remove_tree("sample", "CF-7")
    assert (outside / "keep.txt").exists()
    link = root / ".code-factory/worktrees/CF-8"
    link.symlink_to(outside)
    await service.remove_tree("sample", "CF-8")
    assert not link.is_symlink()
    assert (outside / "keep.txt").exists()  # the link was removed, never followed


async def test_reconcile_drops_rows_of_gone_folders_and_names_unrecorded_ones(
    service: GitService, clone: Path, root: Path
) -> None:
    (root / ".code-factory/worktrees/stray").mkdir()
    import shutil  # noqa: PLC0415

    shutil.rmtree(clone)
    listed = {tree.name: tree for tree in await service.list_trees("sample")}
    assert listed["CF-1"].orphan == "the folder is gone"
    assert not listed["CF-1"].valid
    assert "never trusted" in listed["stray"].orphan
    assert await service.reconcile_trees("sample") == ["stray"]
    assert [t.name for t in await service.list_trees("sample")] == ["stray"]


async def test_a_new_agent_clone_does_not_create_folders_through_a_link(
    service: GitService, root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / ".code-factory").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ConflictError, match="reached by no link"):
        await service.start_worktree("sample", "CF-1")

    assert list(outside.iterdir()) == []


async def test_pinned_review_requires_the_current_branch_commit(
    service: GitService, root: Path, fakes: Fakes
) -> None:
    branch = "ticket/cf-1"
    fakes.tickets["CF-1"] = ticket_ref("CF-1", branch)
    git(root, "branch", branch)
    head = git(root, "rev-parse", branch)
    with pytest.raises(BadRequestError, match="commit ID"):
        await service.start_worktree(root.name, "CF-1", review_head="main")
    with pytest.raises(StaleDispatchError, match="changed"):
        await service.start_worktree(root.name, "CF-1", review_head="a" * 40)
    tree = await service.start_worktree(root.name, "CF-1", review_head=head)
    assert git(Path(tree.path), "rev-parse", "HEAD") == head
    assert tree.name == f"CF-1-review-{head}"
    reused = await service.start_worktree(root.name, "CF-1", review_head=head)
    assert reused.path == tree.path
    assert not reused.made

    builder = await service.start_worktree(root.name, "CF-1")
    commit(tree_of(root, tree.name), "Review notes only")
    await service.fetch_back(root.name, tree.name, branch)
    assert git(root, "rev-parse", branch) == head
    previous = git(Path(tree.path), "rev-parse", "HEAD")
    draft = Path(tree.path) / "review-draft"
    draft.write_text("pending notes")
    with pytest.raises(ConflictError, match="uncommitted"):
        await service.start_worktree(root.name, "CF-1", review_head=head)
    assert draft.read_text() == "pending notes"
    draft.unlink()
    again = await service.start_worktree(root.name, "CF-1", review_head=head)
    assert git(Path(again.path), "rev-parse", "HEAD") == head
    assert git(Path(again.path), "rev-parse", f"refs/review-history/{previous}") == previous
    built = commit(tree_of(root, builder.name), "Implement change", result="done")
    await service.fetch_back(root.name, builder.name, branch)
    assert git(root, "rev-parse", branch) == built


async def test_read_only_commit_is_not_a_shippable_change(root: Path, service: GitService) -> None:
    assert not await service.holds_code(root.name, "main", "HEAD")
    git(root, "switch", "-c", "trial-read")
    git(root, "commit", "--allow-empty", "-m", "Independent read completed")
    assert not await service.holds_code(root.name, "main", "HEAD")
    write(root, "guide.md", "A verified presenter walkthrough")
    git(root, "add", "guide.md")
    git(root, "commit", "-m", "Document the walkthrough")
    assert await service.holds_code(root.name, "main", "HEAD")


async def test_conflict_repair_gets_the_live_pull_target_without_worker_remote_access(
    service: GitService, root: Path, clone: Path, tmp_path: Path
) -> None:
    stale = git(root, "rev-parse", "main")
    editor = tmp_path / "upstream-editor"
    git(root, "clone", "-q", git(root, "remote", "get-url", "origin"), str(editor))
    upstream = commit(editor, "Advance upstream", **{"readme.md": "upstream\n"})
    git(editor, "push", "origin", "HEAD:main")
    ticket = commit(clone, "Change ticket", **{"readme.md": "ticket\n"})
    assert git(clone, "remote") == ""
    assert git(root, "rev-parse", "origin/main") == stale

    base = await service.prepare_repair_base(root.name, clone.name, "main")

    assert base == upstream
    assert git(clone, "rev-parse", "HEAD") == ticket
    assert git(clone, "rev-parse", "main") == stale
    assert git(clone, "show", f"{base}:readme.md") == "upstream"
    assert git(clone, "remote") == ""
    git(clone, "merge", "--no-commit", base, check=False)
    assert git(clone, "diff", "--name-only", "--diff-filter=U") == "readme.md"
    commit(clone, "Resolve using prepared base", **{"readme.md": "ticket and upstream\n"})
    assert git(clone, "rev-parse", "HEAD^2") == base


@pytest.mark.parametrize(
    ("target", "error"),
    [("", "no usable target"), ("missing-target", "Cannot fetch origin branch")],
)
async def test_repair_refuses_an_unavailable_target(
    service: GitService, root: Path, clone: Path, target: str, error: str
) -> None:
    original = git(clone, "rev-parse", "HEAD")
    with pytest.raises(UnavailableError, match=error):
        await service.prepare_repair_base(root.name, clone.name, target)
    assert git(clone, "rev-parse", "HEAD") == original


async def test_repair_requires_an_isolated_clone(service: GitService, root: Path) -> None:
    await service.start_worktree(root.name, "CF-1", owner_by_hand=True)
    with pytest.raises(ConflictError, match="recorded run clone"):
        await service.prepare_repair_base(root.name, "CF-1", "main")


async def test_peer_reconciliation_and_restart_preserve_an_owned_dirty_tree(
    uow: UnitOfWork, tmp_path: Path
) -> None:
    alice_root = make_repo(tmp_path / "alice")
    bob_root = make_repo(tmp_path / "bob")
    owners = Fakes(roots={"sample": alice_root}, tickets={"CF-1": ticket_ref("CF-1")})
    peers = Fakes(roots={"sample": bob_root}, tickets={"CF-1": ticket_ref("CF-1")})
    alice = make_service(uow, owners, factory_id="alice")
    bob = make_service(uow, peers, factory_id="bob")
    await alice.start_worktree("sample", "CF-1")
    assert await alice.peer_branches("sample") == {}
    assert await bob.peer_branches("sample") == {
        "CF-1": (await alice.list_trees("sample"))[0].branch
    }
    assert await bob.peer_branches("other") == {}
    local = tree_of(alice_root)
    write(local, "draft.txt", "unfinished work")
    assert await bob.reconcile_trees("sample") == []
    assert await bob.list_trees("sample") == []
    with pytest.raises(StaleDispatchError, match="belongs to Factory alice"):
        await bob.start_worktree("sample", "CF-1")
    with pytest.raises(StaleDispatchError, match="belongs to Factory alice"):
        await bob.remove_tree("sample", "CF-1")
    restarted = make_service(uow, owners, factory_id="alice")
    assert (await restarted.start_worktree("sample", "CF-1")).path == str(local)
    assert (local / "draft.txt").read_text() == "unfinished work"
    assert not tree_of(bob_root).exists()


async def test_peer_cleanup_cannot_delete_another_factorys_tree_record(
    uow: UnitOfWork, tmp_path: Path
) -> None:
    root = make_repo(tmp_path)
    ports = Fakes(roots={"sample": root}, tickets={"CF-1": ticket_ref()})
    alice = make_service(uow, ports, factory_id="alice")
    tree = await alice.start_worktree("sample", "CF-1")

    async with uow() as session:
        await GitStore(session, "bob").remove_tree("sample", tree.name)
    assert (await alice.validate_tree("sample", tree.name)).worktree == tree.path

    async with uow() as session:
        await GitStore(session, "alice").remove_tree("sample", tree.name)
    with pytest.raises(NotFoundError):
        await alice.validate_tree("sample", tree.name)


async def test_status_reads_only_the_requested_validated_tree(
    service: GitService, clone: Path, fakes: Fakes
) -> None:
    fakes.tickets["CF-2"] = ticket_ref("CF-2")
    await service.start_worktree("sample", "CF-2")
    write(clone, "draft.txt", "uncommitted\n")
    before = service._runner.calls
    assert not await service.tree_has_changes("sample", "CF-2")
    assert await service.tree_has_changes("sample", "CF-1")
    assert service._runner.calls - before == 2


async def test_status_refuses_a_redirected_tree_before_invoking_git(
    service: GitService, clone: Path
) -> None:
    write(clone, ".git/objects/info/alternates", "/somewhere/objects\n")
    before = service._runner.calls
    with pytest.raises(TreeRedirectedError):
        await service.tree_has_changes("sample", "CF-1")
    assert service._runner.calls == before


async def test_branch_setup_hint_only_reads_local_refs_and_keeps_unmerged_work(
    tmp_path: Path,
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, "base", **{"pnpm-lock.yaml": "initial"})
    git(root, "switch", "-c", "ticket")
    ticket = commit(root, "pending work", pending="unmerged")
    git(root, "switch", "main")
    base = commit(root, "new lock", **{"pnpm-lock.yaml": "updated"})
    write(root, "local", "uncommitted")
    runner = GitRunner()
    message = await branch_setup_hint(runner, root, "ticket", "main")
    assert "1 ahead, 1 behind" in message
    assert "lockfile" in message
    assert git(root, "rev-parse", "ticket") == ticket
    assert git(root, "rev-parse", "HEAD") == base
    assert (root / "local").read_text() == "uncommitted"
    same = await branch_setup_hint(runner, root, "ticket", "ticket")
    assert "0 ahead, 0 behind" in same
    assert "lockfile" not in same
    assert "Unable to compare" in await branch_setup_hint(runner, root, "ticket", "absent")


async def test_branch_setup_hint_keeps_original_failure_when_git_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unavailable(*_args: object, **_kwargs: object) -> None:
        raise UnavailableError("internal git detail")

    runner = GitRunner()
    monkeypatch.setattr(runner, "ok", unavailable)
    hint = await branch_setup_hint(runner, tmp_path, "ticket", "main")
    assert "Unable to compare" in hint
    assert "internal git detail" not in hint

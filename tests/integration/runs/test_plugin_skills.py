"""Load reviewed Markdown from real Git objects, never the working copy."""

import argparse
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from code_factory.git.service import PluginTree
from code_factory.platform.errors import BadRequestError, UnavailableError
from code_factory.repositories.service import RepositoryService
from code_factory.runs.cli import skills_command
from code_factory.runs.service.guidance import Guidance
from code_factory.runs.service.plugins import (
    PluginService,
    include_plugins,
    load_plugins,
    plugin_store,
)
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from git_support import commit, make_repo, write

PATH = "plugins/backend/skills/style/SKILL.md"


async def test_plugin_snapshot(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    project = make_repo(tmp_path, "app")
    tree = PluginTree(repo)
    revision = commit(repo, "first", **{PATH: "Use short functions."})
    commit(repo, "next", **{PATH: "New version."})
    write(repo, PATH, "Local changes.")
    store = plugin_store(tmp_path, project)
    await load_plugins(store, "team", tree, revision, [PATH, PATH])
    result = include_plugins(Guidance("Project rules."), await store.installed(), "project")
    assert result.text.startswith("Project rules.")
    assert result.text.endswith("Use short functions.")
    assert result.skills is not None
    assert result.skills.inline == (f"team@{revision}:{PATH}",)
    assert result.skills.offered == result.skills.inline
    assert not plugin_store(tmp_path, repo).read()
    await load_plugins(store, "team", tree, "HEAD", [PATH])
    assert store.read()["team"].skills == {PATH: "New version."}
    store.save("team", None)
    assert not store.read()


async def test_plugin_import_limits(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    tree = PluginTree(repo)
    store = plugin_store(tmp_path, repo)
    link = "skills/link/SKILL.md"
    (repo / link).parent.mkdir(parents=True)
    (repo / link).symlink_to("../../README.md")
    commit(
        repo,
        "skills",
        **{
            PATH: "Original",
            "skills/manual/SKILL.md": "---\ndisable-model-invocation: true\n---\nManual",
            "skills/private/SKILL.md": "Private",
            "skills/private/agents/openai.yaml": "policy:\n  allow_implicit_invocation: false",
            "skills/huge/SKILL.md": "X" * 49000,
            "skills/binary/SKILL.md": "a\0b",
            "skills/empty/SKILL.md": " ",
        },
    )
    _, blobs = await tree.catalog("HEAD")
    assert link not in tree.paths(blobs)
    initial = await load_plugins(store, "team", tree, "HEAD", [PATH])
    for path in [link, "README.md", *tree.paths(blobs)]:
        if path != PATH:
            with pytest.raises(BadRequestError):
                await load_plugins(store, "team", tree, "HEAD", [PATH, path])
    assert store.read() == {"team": initial}
    with pytest.raises(BadRequestError):
        store.save("../bad", None)


def test_plugin_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = make_repo(tmp_path)
    project = make_repo(tmp_path, "app")
    revision = commit(source, "style", **{PATH: "Team conventions"})
    monkeypatch.setenv("CODE_FACTORY_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.chdir(project)
    parser = argparse.ArgumentParser()
    skills_command.configure(parser)

    def command(*words: str) -> str:
        assert skills_command.run is not None
        assert skills_command.run(parser.parse_args(words)) == 0
        return capsys.readouterr().out

    assert command("list", str(source)) == f"{revision}\n{PATH}\n"
    assert revision in command("load", "team", str(source), PATH, "--ref", revision)
    assert command("installed") == f"team@{revision}:{PATH}\n"
    command("remove", "team")
    assert not command("installed")
    with pytest.raises(BadRequestError):
        command("remove", "team")
    with pytest.raises(BadRequestError):
        command("installed", "--project", str(tmp_path))
    with pytest.raises(BadRequestError):
        command("list", str(tmp_path))


async def test_plugin_board(
    app: FastAPI, client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = app.state.services.get(PluginService)
    monkeypatch.setattr(service, "state", tmp_path / "state")
    source = make_repo(tmp_path)
    project = make_repo(tmp_path, "app")
    await app.state.services.get(RepositoryService).track(project)
    ticket = await app.state.services.get(TicketService).create(
        NewTicket(repository="app", title="Check style"), by="owner"
    )
    revision = commit(source, "style", **{PATH: "Use short functions."})
    api = "/api/plugin-skills"
    target = api + "/projects/app"
    assert "app" in (await client.get(api)).json()
    body = {"source": str(source)}
    assert (await client.post(api + "/catalog", json=body)).json() == {
        "revision": revision,
        "paths": [PATH],
    }
    body["revision"] = revision
    preview = await client.post(api + "/preview", json={**body, "path": PATH})
    assert preview.json() == {"text": "Use short functions."}
    assert (await client.post(api + "/preview", json={**body, "path": "README.md"})).is_error
    assert (await client.post(target, json={**body, "paths": [PATH], "name": "team"})).is_success
    assert (await client.get(target)).json() == {"team": {**body, "paths": [PATH]}}
    shared = api + "/marketplaces"
    entry = {**body, "name": "team"}
    assert (await client.get(shared)).json() == [
        {**entry, "projects": {"app": {"revision": revision, "paths": [PATH]}}}
    ]
    assert (await client.delete(shared + "/team")).is_error
    picker = f"/api/tickets/app/{ticket.id}/plugin-skills"
    assert (await client.get(picker)).json() == {"available": ["team:" + PATH], "selected": None}
    assert (await client.put(picker, json={"selected": ["other"]})).is_error
    for selection in ([], ["team:" + PATH], None):
        assert (await client.put(picker, json={"selected": selection})).is_success
        assert (await client.get(picker)).json()["selected"] == selection
    assert (await client.delete(target + "/team")).is_success
    assert (await client.get(target)).json() == {}
    assert (await client.get(shared)).json() == [{**entry, "projects": {}}]
    assert (await client.delete(shared + "/team")).is_success
    assert (await client.post(shared, json=entry)).is_success
    assert (await client.post(shared, json=entry)).is_error
    assert (await client.get(target)).json() == {}


async def test_skill_metadata_and_safe_public_url(tmp_path: Path, client: AsyncClient) -> None:
    source = make_repo(tmp_path)
    manual = "skills/manual/SKILL.md"
    revision = commit(
        source,
        "skills",
        **{
            PATH: "---\ndescription: Check style\n---\nRequires mcp__tools",
            manual: "---\ndisable-model-invocation: true\n---\nmanual",
        },
    )
    body = {"source": str(source), "revision": revision, "paths": [PATH, manual]}
    details = (await client.post("/api/plugin-skills/details", json=body)).json()
    assert details[PATH] == {"description": "Check style", "dependencies": True}
    assert details[manual]["blocked"]
    for invalid in [
        "https://name@github.com/org/project",
        "https://github.com/org/..",
        "https://example.org/a/b",
        "https://github.com/owner/project?token=x",
    ]:
        with pytest.raises(BadRequestError):
            PluginTree.marketplace(tmp_path, invalid)
    remote = PluginTree.marketplace(tmp_path, "https://github.com/example/demo")
    assert remote.root.parent == tmp_path / "marketplace-cache"


async def test_stage_filters_constrain_ticket_overrides(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    tree = PluginTree(repo)
    revision = commit(repo, "rules", **{PATH: "Only for review"})
    store = plugin_store(tmp_path, repo)
    await load_plugins(store, "team", tree, revision, [PATH], stages={PATH: ["review"]})
    selected = ["team:" + PATH]
    assert not include_plugins(Guidance(), store.read(), revision, selected, stage="build").text
    assert (
        "Only for review"
        in include_plugins(Guidance(), store.read(), revision, selected, stage="review").text
    )
    assert not include_plugins(Guidance(), store.read(), revision, [], stage="review").text
    with pytest.raises(BadRequestError):
        await load_plugins(store, "team", tree, revision, [PATH], stages={PATH: []})
    with pytest.raises(BadRequestError):
        await load_plugins(
            store, "team", tree, revision, [PATH], stages={"skills/other/SKILL.md": ["build"]}
        )
    assert store.read()["team"].stages == {PATH: ["review"]}


def test_unreadable_plugin_state_fails_closed(tmp_path: Path) -> None:
    store = plugin_store(tmp_path, make_repo(tmp_path))
    store.choose("CF-1", [])
    ticket = next((store.directory / "tickets").iterdir())
    ticket.write_text("bad json")
    with pytest.raises(UnavailableError):
        store.selection("CF-1")
    (store.directory / "broken.json").write_text("bad json")
    with pytest.raises(UnavailableError):
        store.read()
    (store.directory / "folder.json").mkdir()
    with pytest.raises(UnavailableError):
        store.save("folder", None)


async def test_duplicate_instructions_keep_pinned_sources_and_stage_filters(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    tree = PluginTree(repo)
    store = plugin_store(tmp_path, repo)
    other = "skills/second/SKILL.md"
    body = "检查键盘焦点。" * 50
    revision = commit(repo, "skills", **{PATH: body, other: body})
    await load_plugins(store, "team", tree, revision, [PATH, other], stages={PATH: ["build"]})
    result = include_plugins(Guidance(), store.read(), revision, stage="build")
    assert result.text.count(body) == 1
    assert result.skills is not None
    assert result.skills.inline == (f"team@{revision}:{PATH}", f"team@{revision}:{other}")
    assert all(key in result.text for key in result.skills.inline)
    assert len(result.text.encode()) < 2 * len(body.encode())
    review = include_plugins(Guidance(), store.read(), revision, stage="review")
    assert PATH not in review.text
    assert body in review.text
    huge = "x" * 25000
    commit(repo, "oversized", **{PATH: huge, other: huge})
    with pytest.raises(BadRequestError, match="48 KB"):
        await load_plugins(store, "team", tree, "HEAD", [PATH, other])

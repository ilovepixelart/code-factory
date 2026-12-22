"""Editing a Git connection never moves a checkout or forwards a saved token to a new host."""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from code_factory.commands.service import projects as project_module
from code_factory.commands.service.projects import ProjectService
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine, create_session_factory
from code_factory.platform.errors import ConflictError, DatabaseUnavailableError, UnavailableError
from code_factory.platform.text.git_host import GitHost, HostedRepository
from code_factory.settings.service import Projects, Provider

API = "/api/git-providers"
OLD = "fixture-old-canary"
NEW = "fixture-new-canary"
ORIGIN = "https://github.com/team/site"


@pytest.fixture
def keys() -> dict[str, SecretStr]:
    return {}


@pytest.fixture
def service(
    app: FastAPI,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> ProjectService:
    projects = app.state.services.get(ProjectService)
    assert isinstance(projects, ProjectService)
    projects.state = tmp_path.resolve() / "fixtures"

    async def save(name: str, value: SecretStr) -> None:
        keys[name] = value

    async def forget(name: str) -> bool:
        return keys.pop(name, None) is not None

    async def read(name: str) -> SecretStr | None:
        return keys.get(name)

    async def listing(provider: Provider, key: SecretStr | None) -> list[HostedRepository]:
        if provider.namespace == "denied":
            raise UnavailableError("Check read access.")
        if provider.host == GitHost.GITLAB:
            assert key == SecretStr(NEW)
        if provider.namespace == "corrected":
            assert key == SecretStr(OLD)
        return [HostedRepository(provider.host, (*provider.namespace.split("/"), "site"))]

    monkeypatch.setattr(projects.agents, "save_provider_token", save)
    monkeypatch.setattr(projects.agents, "forget_key", forget)
    monkeypatch.setattr(projects.agents, "read_key", read)
    monkeypatch.setattr(project_module, "catalog", listing)
    return projects


async def add(
    client: httpx.AsyncClient, token: str | None = OLD, name: str = "team"
) -> dict[str, Any]:
    response = await client.post(API, json={"host": "github", "namespace": name, "token": token})
    assert response.status_code == 201
    assert "CF_GIT_PROVIDER_" not in response.text
    assert OLD not in response.text
    return response.json()


def edit(provider: dict[str, Any], namespace: str) -> dict[str, str]:
    return {
        "host": provider["host"],
        "namespace": namespace,
        "replace_id": provider["id"],
        "revision": provider["revision"],
    }


async def test_edit_account_preserves_the_id_and_keeps_its_token_only_on_the_same_service(
    client: httpx.AsyncClient, service: ProjectService, keys: dict[str, SecretStr]
) -> None:
    old = await add(client)
    assert old["repository_count"] == 0
    before = dict(keys)
    corrected = await client.post(API, json=edit(old, " corrected "))
    assert corrected.status_code == 201
    current = corrected.json()
    assert current["id"] == old["id"]
    assert current["namespace"] == "corrected"
    assert current["revision"] != old["revision"]
    assert current["token_set"]
    assert keys == before
    assert await service.options(old["id"]) == ["https://github.com/corrected/site"]

    change = {**edit(current, "group/area"), "host": "gitlab"}
    refused = await client.post(API, json=change)
    assert refused.status_code == 400
    assert "new token" in refused.text
    assert keys == before
    updated = await client.post(API, json={**change, "token": NEW})
    assert updated.status_code == 201
    assert updated.json()["host"] == "gitlab"
    assert updated.json()["id"] == old["id"]
    assert list(keys.values()) == [SecretStr(NEW)]
    assert NEW not in updated.text
    assert (await client.get(API)).json() == [updated.json()]


async def test_public_edit_rejects_stale_forms_and_duplicate_names(
    client: httpx.AsyncClient, service: ProjectService, keys: dict[str, SecretStr]
) -> None:
    old = await add(client, None)
    taken = await add(client, None, "existing")
    assert (await client.post(API, json=edit(old, "EXISTING"))).status_code == 409
    public = await client.post(API, json=edit(old, "other"))
    assert public.status_code == 201
    assert public.json()["token_set"] is False
    assert (await client.post(API, json=edit(old, "lost"))).status_code == 409
    assert await service.options(old["id"]) == ["https://github.com/other/site"]
    assert len(await service.store.providers()) == 2
    assert (await client.post(API, json=edit(taken, "existing"))).status_code == 400
    assert not keys


async def test_rejected_edit_keeps_the_original_account_and_secret(
    client: httpx.AsyncClient, service: ProjectService, keys: dict[str, SecretStr]
) -> None:
    old = await add(client)
    before = dict(keys)
    body = edit(old, "denied")
    denied = await client.post(API, json={**body, "token": NEW})
    assert denied.status_code == 503
    assert keys == before
    assert NEW not in denied.text
    assert (await client.get(API)).json() == [old]
    del body["replace_id"]
    assert (await client.post(API, json=body)).status_code == 400
    assert await service.options(old["id"]) == [ORIGIN]


async def test_check_access_compares_saved_links_without_exposing_or_changing_the_catalog(
    client: httpx.AsyncClient,
    service: ProjectService,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = await add(client)
    monkeypatch.setattr(project_module, "clone", AsyncMock(return_value=service.state / "site"))
    registered = await client.post(
        "/api/projects", json={"provider": provider["id"], "origin": ORIGIN}
    )
    assert registered.status_code == 201
    [current] = (await client.get(API)).json()
    url = f"{API}/{current['id']}/access"
    before = dict(keys)
    check = await client.get(url)
    assert check.json() == {"visible": 1, "linked_visible": 1, "revision": current["revision"]}
    different = HostedRepository(GitHost.GITHUB, ("team", "private-canary"))
    monkeypatch.setattr(project_module, "catalog", AsyncMock(return_value=[different]))
    hidden = await client.get(url)
    assert hidden.json() == {"visible": 1, "linked_visible": 0, "revision": current["revision"]}
    assert keys == before
    assert (await client.get(API)).json() == [current]
    keys.clear()
    unavailable = await client.get(url)
    assert unavailable.status_code == 409
    assert OLD not in unavailable.text
    assert (await client.get(f"{API}/unknown/access")).status_code == 404


async def test_sources_only_link_exact_tracked_roots_on_this_factory(
    client: httpx.AsyncClient, service: ProjectService, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = await add(client)
    root = service.state / "managed" / "site"
    monkeypatch.setattr(project_module, "clone", AsyncMock(return_value=root))
    registration = await client.post(
        "/api/projects", json={"provider": provider["id"], "origin": ORIGIN}
    )
    assert registration.status_code == 201
    await service.repositories.track(service.state / "local")
    other = Projects(service.store.uow, "other-factory")
    assert await other.checkout_links() == {}
    monkeypatch.setattr(project_module, "catalog", AsyncMock(side_effect=AssertionError))
    response = await client.get("/api/repository-sources")
    assert response.status_code == 200
    assert response.json() == {"site": provider["id"], "local": None}
    assert str(service.state) not in response.text
    assert OLD not in response.text
    assert await service.repositories.untrack(root)
    await service.repositories.track(service.state / "different" / "site")
    assert (await client.get("/api/repository-sources")).json() == {"site": None, "local": None}
    [saved] = (await client.get(API)).json()
    assert saved["repository_count"] == 1


async def test_attached_checkout_keeps_its_origin_and_requires_visible_access(
    client: httpx.AsyncClient,
    service: ProjectService,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await add(client)
    root = service.state / "site"
    monkeypatch.setattr(project_module, "clone", AsyncMock(return_value=root))
    register = await client.post("/api/projects", json={"provider": before["id"], "origin": ORIGIN})
    assert register.status_code == 201
    [current] = (await client.get(API)).json()
    assert current["repository_count"] == 1
    assert current["revision"] != before["revision"]
    assert (await client.post(API, json=edit(before, "other"))).status_code == 409
    wrong = await client.post(API, json=edit(current, "other"))
    assert wrong.status_code == 409
    assert "linked" in wrong.text
    assert (await service.store.read(root)).origin == ORIGIN
    rotate = {**edit(current, "team"), "token": NEW}
    with monkeypatch.context() as changes:
        changes.setattr(project_module, "catalog", AsyncMock(return_value=[]))
        hidden = await client.post(API, json=rotate)
        assert hidden.status_code == 409
        assert "list" in hidden.text
        assert list(keys.values()) == [SecretStr(OLD)]
    replaced = await client.post(API, json=rotate)
    assert replaced.status_code == 201
    assert replaced.json()["repository_count"] == 1
    assert list(keys.values()) == [SecretStr(NEW)]
    assert (await client.post(API, json=rotate)).status_code == 409
    assert await service.repositories.untrack(root)
    [detached] = (await client.get(API)).json()
    assert detached["repository_count"] == 1
    assert (await client.post(API, json=edit(detached, "other"))).status_code == 409


async def test_edited_connection_rejects_late_checkout_registration(
    client: httpx.AsyncClient,
    service: ProjectService,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    before = await add(client)
    staging = tmp_path / "checkout-fixture"
    root = staging / "site"
    root.mkdir(parents=True)

    async def clone(*_args: object) -> Path:
        saved = await client.post(API, json=edit(before, "updated"))
        assert saved.status_code == 201
        return root

    monkeypatch.setattr(project_module, "clone", clone)
    result = await client.post("/api/projects", json={"provider": before["id"], "origin": ORIGIN})
    assert result.status_code == 409
    assert not staging.exists()
    assert await service.repositories.list() == []
    assert (await service.store.read(root)).provider is None
    assert (await service.store.provider(before["id"])).namespace == "updated"


@pytest.fixture
async def independent(settings: Settings, serve_env: dict[str, str]) -> AsyncGenerator[Projects]:
    """Real commits on independent connections inside a disposable schema."""
    target = settings.model_copy(update={"db_schema": serve_env["CODE_FACTORY_DB_SCHEMA"]})
    engine = create_engine(target)
    try:
        yield Projects(UnitOfWork(create_session_factory(engine)), "provider-edits")
    finally:
        await engine.dispose()


async def test_two_providers_cannot_move_to_the_same_account_together(
    independent: Projects,
) -> None:
    left = Provider("left", GitHost.GITHUB, "left", "")
    right = Provider("right", GitHost.GITHUB, "right", "")
    for item in (left, right):
        await independent.connect(item, None)
    outcomes = await asyncio.gather(
        independent.connect(replace(left, namespace="Team"), left),
        independent.connect(replace(right, namespace="team"), right),
        return_exceptions=True,
    )
    assert outcomes.count(None) == 1
    assert sum(isinstance(error, ConflictError) for error in outcomes) == 1
    accounts = [item.namespace.lower() for item in await independent.providers()]
    assert accounts.count("team") == 1
    assert len(accounts) == 2


async def test_late_edit_does_not_replace_the_credential_after_another_save(
    independent: Projects,
    client: httpx.AsyncClient,
    service: ProjectService,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service.settings, "projects", independent)
    provider = await add(client)
    both_read = asyncio.Barrier(2)

    async def list_together(*_args: object) -> list[HostedRepository]:
        async with asyncio.timeout(6):
            await both_read.wait()
        return []

    monkeypatch.setattr(project_module, "catalog", list_together)
    writes = [
        client.post(API, json={**edit(provider, name), "token": NEW}) for name in ("left", "right")
    ]
    results = await asyncio.gather(*writes)
    assert sorted(response.status_code for response in results) == [201, 409]
    [winner] = [response.json() for response in results if response.status_code == 201]
    assert (await client.get(API)).json() == [winner]
    current = await service.store.provider(winner["id"])
    assert keys == {current.credential: SecretStr(NEW)}


async def test_provider_account_and_links_are_scoped_to_one_factory(
    client: httpx.AsyncClient, service: ProjectService, tmp_path: Path
) -> None:
    current = await add(client, None)
    provider = await service.store.provider(current["id"])
    other = Projects(service.store.uow, "another-factory")
    await other.connect(provider, None)
    async with other.uow() as session:
        await other.initialize(session, tmp_path / "site", provider, ORIGIN)
    assert (await client.get(API)).json() == [current]
    assert (await client.post(API, json=edit(current, "renamed"))).status_code == 201
    assert (await other.provider(provider.id)).namespace == "team"
    with pytest.raises(ConflictError, match="changed"):
        await other.connect(provider, provider)
    linked = await other.provider(provider.id)
    moved = replace(linked, namespace="unexpected")
    with pytest.raises(ConflictError, match="linked repositories"):
        await other.connect(moved, linked)


async def test_unknown_provider_edits_do_not_read_or_change_the_saved_key(
    client: httpx.AsyncClient,
    service: ProjectService,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = await add(client)
    read = AsyncMock()
    monkeypatch.setattr(service.agents, "read_key", read)
    body = edit(old, "other")
    missing = await client.post(API, json={**body, "replace_id": "absent"})
    assert missing.status_code == 404
    read.assert_not_awaited()
    assert list(keys.values()) == [SecretStr(OLD)]
    assert (await client.get(API)).json() == [old]


async def test_unavailable_keyring_keeps_an_edit_from_changing_the_account(
    client: httpx.AsyncClient,
    service: ProjectService,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = await add(client)
    locked = AsyncMock(side_effect=UnavailableError("Credential storage unavailable."))
    monkeypatch.setattr(service.agents, "save_provider_token", locked)
    result = await client.post(API, json={**edit(old, "other"), "token": NEW})
    assert result.status_code == 503
    assert list(keys.values()) == [SecretStr(OLD)]
    assert (await client.get(API)).json() == [old]


async def test_lost_commit_acknowledgement_does_not_discard_a_possibly_active_key(
    client: httpx.AsyncClient,
    service: ProjectService,
    keys: dict[str, SecretStr],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    old = await add(client)
    commit = service.store.connect

    async def lose_reply(item: Provider, previous: Provider | None) -> None:
        await commit(item, previous)
        raise DatabaseUnavailableError("Lost commit acknowledgement.")

    monkeypatch.setattr(service.store, "connect", lose_reply)
    response = await client.post(API, json={**edit(old, "after"), "token": NEW})
    assert response.status_code == 503
    stored = await service.store.provider(old["id"])
    assert await service.key(stored) == SecretStr(NEW)
    assert SecretStr(OLD) in keys.values()
    assert "Reload" in response.text
    assert stored.credential not in caplog.text
    assert NEW not in caplog.text
    assert OLD not in caplog.text


async def test_account_edit_reports_unconfirmed_local_cleanup_after_success(
    client: httpx.AsyncClient,
    service: ProjectService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = await add(client)
    monkeypatch.setattr(service.agents, "forget_key", AsyncMock(return_value=False))
    saved = await client.post(API, json={**edit(old, "after"), "token": NEW})
    assert saved.status_code == 201
    assert saved.json()["cleanup_pending"] is True
    assert NEW not in saved.text
    assert OLD not in saved.text
    assert "CF_GIT_PROVIDER_" not in saved.text
    assert await service.options(old["id"]) == ["https://github.com/after/site"]

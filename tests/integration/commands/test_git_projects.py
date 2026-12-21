"""Real Git and PostgreSQL, with no network provider or real credential lookup."""

import asyncio
import tomllib
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from code_factory.commands.service import managed
from code_factory.commands.service.projects import ProjectService
from code_factory.git.adapters.runner import GitRunner
from code_factory.git.service import GitService
from code_factory.platform.errors import ConflictError, UnavailableError
from code_factory.platform.process import ProcessResult, run_process
from code_factory.platform.text.git_auth import ManagedRemote
from code_factory.platform.text.git_host import hosted_repository
from code_factory.repositories.service import RepositoryService
from code_factory.settings.models.errors import ConfigUnjudgedError
from code_factory.settings.rules.config_help import CONFIG_HELP
from code_factory.settings.rules.project import overlay
from code_factory.settings.service import SettingsService
from code_factory.tickets.service import TicketService
from git_support import commit, git

FAKE = "fixture-only-canary"
URL = "https://dev.azure.com/team/Shop/_git/web"


@pytest.fixture
def projects(app: FastAPI, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ProjectService:
    service = app.state.services.get(ProjectService)
    assert isinstance(service, ProjectService)
    service.state = tmp_path.resolve() / "state"
    storage: dict[str, SecretStr] = {}

    async def store(name: str, value: SecretStr) -> None:
        storage[name] = value

    async def read(name: str) -> SecretStr:
        return storage[name]

    monkeypatch.setattr(service.agents, "save_provider_token", store)
    monkeypatch.setattr(service.agents, "read_key", read)
    monkeypatch.setattr(service.agents, "forget_key", AsyncMock())

    async def respond(_self: object, request: httpx.Request) -> httpx.Response:
        assert FAKE not in str(request.url)
        if request.url.host == "dev.azure.com":
            assert request.headers["authorization"].startswith("Basic ")
            assert request.url.params["api-version"] == "7.1"
            rows = {"value": [{"project": {"name": "Shop"}, "name": "web"}]}
        elif request.url.host == "api.github.com":
            assert request.headers["authorization"] == "Bearer " + FAKE
            rows = [{"html_url": "https://github.com/team/api"}]
        else:
            assert request.url.host == "gitlab.com"
            assert request.headers["PRIVATE-TOKEN"] == FAKE
            rows = [{"web_url": "https://gitlab.com/team/sub/tools"}]
        return httpx.Response(200, json=rows, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    return service


async def configure(client: httpx.AsyncClient, host: str) -> str:
    result = await client.post(
        "/api/git-providers", json={"namespace": "team", "host": host, "token": FAKE}
    )
    assert result.status_code == 201
    assert FAKE not in result.text
    return str(result.json()["id"])


async def test_three_providers_are_independent_and_secrets_are_write_only(
    client: httpx.AsyncClient, projects: ProjectService, caplog: pytest.LogCaptureFixture
) -> None:
    for host, expected in [
        ("github", "https://github.com/team/api"),
        ("gitlab", "https://gitlab.com/team/sub/tools"),
        ("azure", URL),
    ]:
        identity = await configure(client, host)
        assert (await client.get(f"/api/git-providers/{identity}/repositories")).json() == [
            expected
        ]
    response = await client.get("/api/git-providers")
    assert len(response.json()) == 3
    assert FAKE not in response.text
    assert all(
        item.credential.startswith("CF_GIT_PROVIDER_") for item in await projects.store.providers()
    )
    for forged in [
        "file:///tmp/local",
        "https://evil.invalid/x",
        "https://github.com/team/api",
        URL + "/../bad",
    ]:
        assert (
            await client.post("/api/projects", json={"provider": identity, "origin": forged})
        ).is_error
    assert FAKE not in caplog.text


async def _verify_checkout(
    projects: ProjectService, root: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert git(root, "remote", "get-url", "origin") == URL
    assert (root / "README").read_text() == "safe"
    assert FAKE not in (root / ".git/config").read_text()
    assert FAKE not in caplog.text
    assert (await projects.settings.load(root)).checks is None
    assert (await projects.edit("web")).origin == URL
    remote = await projects.managed_origin(root)
    assert remote
    assert remote.remote.web == URL
    assert await projects.managed_origin(tmp_path) is None


async def _verify_origin_recovery(
    client: httpx.AsyncClient, root: Path, body: dict[str, str]
) -> None:
    other = "https://other.invalid/repo"
    git(root, "remote", "set-url", "origin", other)
    changed = await client.post("/api/projects", json=body)
    assert changed.status_code == 409
    assert other not in changed.text
    assert git(root, "remote", "get-url", "origin") == other
    git(root, "remote", "set-url", "origin", URL)
    for key in ("url", "pushurl"):
        git(root, "config", "--add", f"remote.origin.{key}", other)
        assert (await client.post("/api/projects", json=body)).status_code == 409
        git(root, "config", "--unset", f"remote.origin.{key}", other)
    assert (await client.post("/api/projects", json=body)).json() == {"name": "web"}


async def test_clone_failure_retry_and_existing_checkout(
    client: httpx.AsyncClient,
    projects: ProjectService,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    commit(
        source,
        "base",
        **{".code-factory/config.toml": '[checks]\nmain="never-run"', "README": "safe"},
    )
    attempts = []

    async def local(
        argv: list[str], *, cwd: Path, env: dict[str, str], timeout_s: float
    ) -> ProcessResult:
        assert FAKE not in " ".join(argv)
        if "clone" in argv:
            assert argv[-2] == URL
            assert env["GIT_CONFIG_VALUE_0"].startswith("Authorization: Basic ")
            attempts.append(cwd)
            if len(attempts) == 1:
                Path(argv[-1]).mkdir()  # noqa: ASYNC240  # local test fixture
                return ProcessResult(1, b"", FAKE.encode())
            argv[-2] = str(source)
            env = {k: v for k, v in env.items() if not k.startswith("GIT_CONFIG_")}
            env["GIT_ALLOW_PROTOCOL"] = "file"
            env["GIT_CONFIG_NOSYSTEM"] = "1"
            env["GIT_CONFIG_GLOBAL"] = "/dev/null"
        else:
            assert "GIT_CONFIG_VALUE_0" not in env
        result = await run_process(argv, cwd=cwd, env=env, timeout_s=timeout_s)
        if "clone" in argv and result.code == 0:
            git(Path(argv[-1]), "remote", "set-url", "origin", URL)
        return result

    monkeypatch.setattr(managed, "run_process", local)
    body = {"provider": await configure(client, "azure"), "origin": URL}
    failed = await client.post("/api/projects", json=body)
    assert failed.is_error
    assert FAKE not in failed.text
    assert len(attempts) == 1
    assert not attempts[0].exists()
    assert (await client.get("/api/projects")).json() == []
    retries = await asyncio.gather(*(client.post("/api/projects", json=body) for _ in range(2)))
    assert [response.json() for response in retries] == [{"name": "web"}] * 2
    assert len(attempts) == 2
    root = await projects.repositories.get("web")
    await _verify_checkout(projects, root, tmp_path, caplog)
    await _verify_origin_recovery(client, root, body)
    monkeypatch.setattr(projects, "_owned", lambda _: False)
    with pytest.raises(ConflictError, match="missing"):
        await projects.managed_origin(root)
    assert (await client.post("/api/projects", json=body)).is_error
    assert len(attempts) == 2


async def test_legacy_import_edit_and_project_group_trees(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    services = app.state.services
    settings = services.get(SettingsService)
    for index, name in enumerate(("api", "web"), 1):
        root = tmp_path / name
        root.mkdir()
        git(root, "init", "-q", "-b", "main")
        legacy = '[checks]\nmain="legacy"'
        commit(root, "start", **{".code-factory/config.toml": legacy, "project": name})
        await services.get(RepositoryService).track(root)
        url = f"/api/projects/{name}/settings"
        assert (await client.get(url)).json()["config"] == legacy
        assert (await client.post(url, json={"revision": 0, "config": "invalid = ["})).is_error
        body = {"revision": 0, "config": f'[checks]\nmain="{name}"\n[agents]\nslots={index}'}
        assert (await client.post(url, json=body)).json()["revision"] == 1
        assert (await client.post(url, json=body)).status_code == 409
        assert (root / ".code-factory/config.toml").read_text() == legacy
        (root / ".code-factory/config.toml").write_text("invalid = [")
        assert not (await settings.check_config(root)).problems
        assert (await settings.load(root)).checks.main == name
        git(root, "restore", ".code-factory/config.toml")
    group = await client.post(
        "/api/ticket-groups",
        json={
            "title": "Change both",
            "repositories": ["api", "web"],
            "primary_first": True,
            "scopes": {"web": "client only"},
        },
    )
    assert group.status_code == 201
    first, second = [
        await services.get(TicketService).get(t["id"]) for t in group.json()["tickets"]
    ]
    assert "wait-review-" + first.id in second.labels
    assert "client only" in second.description
    for ticket in (first, second):
        tree = await services.get(GitService).start_worktree(ticket.repository, ticket.id)
        assert (Path(tree.path) / "project").read_text() == ticket.repository
    assert (
        await client.post("/api/projects/api/settings", json={"revision": 1, "config": ""})
    ).is_success
    assert (await settings.load(tmp_path / "api")).checks is None


async def test_override_is_explicit_live_and_reversible(
    client: httpx.AsyncClient, projects: ProjectService, tmp_path: Path
) -> None:
    root = tmp_path / "web"
    folder = root / ".code-factory"
    folder.mkdir(parents=True)
    await projects.repositories.track(root)
    local = folder / "config.toml"
    local.write_text('[agents]\nslots=2\nallowed_domains=["local.test"]')
    target = "/api/projects/web/settings"
    config = '[agents]\nslots=1\nallowed_domains=["db.test"]\n[checks]\nmain="echo db"'
    response = await client.post(
        target, json={"config": config, "revision": 0, "allow_override": True}
    )
    assert response.status_code == 200
    assert response.json()["override_keys"] == ["agents.slots", "agents.allowed_domains"]
    stored = await projects.store.read(root)
    assert stored.config == config
    effective = await projects.settings.load(root)
    assert effective.agents is not None
    assert effective.agents.slots == 2
    assert list(effective.agents.allowed_domains or []) == ["local.test"]
    assert effective.checks is not None
    assert effective.checks.main == "echo db"
    local.write_text("[agents]\nslots=3")
    assert (await projects.settings.load(root)).model_dump()["agents"]["slots"] == 3
    local.write_text("[agents]\nslots=-2")
    assert (await client.get(target)).json()["problem"]
    with pytest.raises(UnavailableError):
        await projects.settings.load(root)
    assert (
        await client.post(target, json={"config": config, "revision": 1, "allow_override": False})
    ).is_success
    assert (await projects.settings.load(root)).model_dump()["agents"]["slots"] == 1


async def test_catalog_matches_editor_and_hides_provider_secret_on_error(
    client: httpx.AsyncClient, projects: ProjectService, monkeypatch: pytest.MonkeyPatch
) -> None:
    fields = (await client.get("/api/project-options")).json()
    assert {f["section"] + "." + f["key"] for f in fields} == set(CONFIG_HELP)

    async def reject(_self: object, request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=FAKE, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject)
    response = await client.post(
        "/api/git-providers", json={"host": "azure", "namespace": "team", "token": FAKE}
    )
    assert response.is_error
    assert FAKE not in response.text
    assert await projects.store.providers() == []


async def test_managed_checkout_refuses_symlink_storage(
    client: httpx.AsyncClient, projects: ProjectService, tmp_path: Path
) -> None:
    victim = tmp_path / "owner"
    victim.mkdir()
    (victim / "keep").write_text("existing")
    projects.state.mkdir()
    (projects.state / "projects").symlink_to(victim, target_is_directory=True)
    response = await client.post(
        "/api/projects", json={"origin": URL, "provider": await configure(client, "azure")}
    )
    assert response.status_code == 409
    assert (victim / "keep").read_text() == "existing"
    assert (await client.get("/api/projects")).json() == []


async def test_token_rotation_preserves_provider_and_rejects_wrong_namespace(
    client: httpx.AsyncClient, projects: ProjectService
) -> None:
    identity = await configure(client, "azure")
    first = await projects.store.provider(identity)
    body = {"host": "azure", "namespace": "team", "token": FAKE, "replace_id": identity}
    wrong = await client.post("/api/git-providers", json={**body, "namespace": "other"})
    assert wrong.is_error
    assert await projects.store.provider(identity) == first
    changed = await client.post("/api/git-providers", json=body)
    assert changed.json()["id"] == identity
    assert FAKE not in changed.text
    assert (await projects.store.provider(identity)).credential != first.credential
    assert await projects.options(identity) == [URL]
    assert len(await projects.store.providers()) == 1


async def test_rotation_reports_unconfirmed_cleanup_without_disclosing_credentials(
    client: httpx.AsyncClient,
    projects: ProjectService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    identity = await configure(client, "azure")
    old = await projects.store.provider(identity)
    monkeypatch.setattr(projects.agents, "forget_key", AsyncMock(return_value=False))
    body = {"host": "azure", "namespace": "team", "token": FAKE, "replace_id": identity}
    assert (await client.post("/api/git-providers", json=body)).status_code == 201
    assert (await projects.store.provider(identity)).credential != old.credential
    assert "revoke any unused token" in caplog.text
    assert old.credential not in caplog.text
    assert FAKE not in caplog.text


async def test_private_remote_tip_returns_only_the_requested_validated_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = hosted_repository(URL)
    assert remote is not None
    origin = AsyncMock(return_value=ManagedRemote(remote, SecretStr(FAKE)))
    runner = GitRunner(origin=origin, program=Path("/usr/bin/git"))
    tip = "a" * 40 + "\trefs/heads/main\n"
    output = FAKE + "\trefs/heads/main\n" + "b" * 40 + "\trefs/heads/other\n" + tip
    mock = AsyncMock(
        side_effect=[
            ProcessResult(0, URL.encode(), b""),
            ProcessResult(0, output.encode(), FAKE.encode()),
        ]
    )
    monkeypatch.setattr("code_factory.git.adapters.runner.run_process", mock)
    result = await runner.run(tmp_path, ["ls-remote", "origin", "refs/heads/main"])
    assert result.stdout == tip
    assert result.stderr == ""
    assert mock.await_args is not None
    assert "GIT_CONFIG_VALUE_0" in mock.await_args.kwargs["env"]
    assert FAKE not in str(mock.await_args.args)


async def test_origin_change_blocks_credential_forwarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = hosted_repository(URL)
    assert remote is not None
    origin = AsyncMock(return_value=ManagedRemote(remote, SecretStr(FAKE)))
    runner = GitRunner(origin=origin, program=Path("/usr/bin/git"))
    mock = AsyncMock(return_value=ProcessResult(0, b"https://other.invalid/repo", b""))
    monkeypatch.setattr("code_factory.git.adapters.runner.run_process", mock)
    with pytest.raises(ConflictError, match="origin changed"):
        await runner.run(tmp_path, ["fetch", "-q", "origin"])
    assert mock.await_count == 1
    assert mock.await_args is not None
    assert "GIT_CONFIG_VALUE_0" not in mock.await_args.kwargs["env"]
    mock.side_effect = [ProcessResult(0, URL.encode(), b""), ProcessResult(1, b"", FAKE.encode())]
    failed = await runner.run(tmp_path, ["fetch", "-q", "origin"])
    assert not failed.ok
    assert FAKE not in failed.stderr
    assert FAKE not in str(mock.await_args.args)
    assert mock.await_args.kwargs["env"]["GIT_CONFIG_KEY_0"] == f"http.{URL}.extraHeader"


async def test_duplicate_provider_and_missing_credential_do_not_replace_account(
    client: httpx.AsyncClient, projects: ProjectService, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity = await configure(client, "azure")
    previous = await projects.store.provider(identity)
    for namespace, token in [
        ("team", FAKE),
        ("team", None),
        ("team", "invalid token"),
        ("a/b", FAKE),
        ("..", FAKE),
    ]:
        reply = await client.post(
            "/api/git-providers", json={"host": "azure", "namespace": namespace, "token": token}
        )
        assert reply.is_error
        assert FAKE not in reply.text
    assert await projects.store.provider(identity) == previous
    monkeypatch.setattr(projects.agents, "read_key", AsyncMock(return_value=None))
    with pytest.raises(ConflictError, match="unavailable"):
        await projects.options(identity)


async def test_public_user_catalog_without_token_and_invalid_page(
    client: httpx.AsyncClient, projects: ProjectService, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = []

    async def respond(_self: object, request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        paths.append(request.url.path)
        if "/orgs/" in request.url.path:
            return httpx.Response(404, request=request)
        rows = [{"html_url": "https://github.com/team/app"}] if len(paths) == 2 else {}
        return httpx.Response(200, json=rows, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    result = await client.post("/api/git-providers", json={"host": "github", "namespace": "team"})
    assert result.status_code == 201
    assert paths == ["/orgs/team/repos", "/users/team/repos"]
    identity = result.json()["id"]
    with pytest.raises(UnavailableError):
        await projects.options(identity)
    assert paths[-1] == "/users/team/repos"


async def test_missing_git_fails_before_reserving_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = hosted_repository(URL)
    assert remote
    assert ManagedRemote(remote, None).environment() == {}
    monkeypatch.setattr(managed, "find_program", AsyncMock(return_value=None))
    with pytest.raises(UnavailableError, match="Install Git"):
        await managed.clone(tmp_path, remote, None)
    assert not (tmp_path / "projects").exists()


def test_overrides_replace_repeated_entries_and_retain_model_map() -> None:
    base = '[agents]\nmodels = { brd = "sonnet" }'
    local = '[[blueprints]]\nprofile="bug-fix"\nlabel="ui"\nregression="run-tests"'
    text, keys = overlay(base, local)
    assert keys == ["blueprints"]
    assert tomllib.loads(text) == tomllib.loads(base) | tomllib.loads(local)
    with pytest.raises(ConfigUnjudgedError):
        overlay(base, "[broken")

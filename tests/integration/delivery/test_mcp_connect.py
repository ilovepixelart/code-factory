"""Exercise owner OAuth and custom servers with no real network or account access."""

import asyncio
import base64
import hashlib
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from fastmcp import FastMCP
from pydantic import SecretStr

from code_factory.agents.service import AgentService
from code_factory.delivery.routes import router
from code_factory.delivery.service.atlassian import SitePreference
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnavailableError,
)
from code_factory.platform.mcp import custom, local_stdio
from code_factory.platform.mcp import jira_login as jira
from code_factory.platform.mcp.atlassian import Atlassian
from code_factory.platform.mcp.grants import GrantRule, Grants, fingerprint
from code_factory.platform.services import Services


@pytest.fixture
def login(monkeypatch: pytest.MonkeyPatch) -> jira.JiraLogin:
    vault: dict[str, str] = {}
    monkeypatch.setattr(jira.keyring, "get_password", lambda s, k: vault.get(s + k))
    monkeypatch.setattr(jira.keyring, "set_password", lambda s, k, v: vault.update({s + k: v}))
    monkeypatch.setattr(jira.keyring, "delete_password", lambda s, k: vault.pop(s + k))
    return jira.JiraLogin("test", "http://127.0.0.1:4000", "")


def fake_issuer(
    login: jira.JiraLogin, fields: dict[str, list[str]], method: str = "none"
) -> httpx.MockTransport:
    issuer = jira.AUTH + "/example"

    def reply(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/v2/mcp"):
            return httpx.Response(
                200, json={"resource": jira.RESOURCE, "authorization_servers": [issuer]}
            )
        if path.endswith("/example"):
            return httpx.Response(
                200,
                json={
                    "issuer": issuer,
                    "authorization_endpoint": jira.AUTH + "/authorize",
                    "token_endpoint": jira.AUTH + "/oauth/token",
                    "registration_endpoint": issuer + "/register",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if path.endswith("/register"):
            assert json.loads(request.content)["redirect_uris"] == [login.callback]
            return httpx.Response(
                201,
                json={
                    "client_id": "public",
                    "token_endpoint_auth_method": method,
                    "client_secret": "unused-test-secret",
                    "redirect_uris": [login.callback],
                    "disabled": False,
                },
            )
        assert path == "/oauth/token"
        fields.update(parse_qs(request.content.decode()))
        assert "client_secret" not in fields
        return httpx.Response(
            200,
            json={
                "access_token": "example-secret",
                "refresh_token": "rotating",
                "expires_in": 3600,
            },
        )

    return httpx.MockTransport(reply)


async def test_oauth_round_trip(login: jira.JiraLogin, monkeypatch: pytest.MonkeyPatch) -> None:
    fields: dict[str, list[str]] = {}
    real = httpx.AsyncClient
    monkeypatch.setattr(
        jira.httpx, "AsyncClient", lambda **kw: real(transport=fake_issuer(login, fields), **kw)
    )
    provider = FastMCP("sites")

    @provider.tool(name="getAccessibleAtlassianResources")
    async def resources() -> list[dict[str, str]]:
        return [
            {"url": "https://alpha.atlassian.net"},
            {"url": "https://beta.atlassian.net"},
            {"url": "https://outside.example"},
        ]

    monkeypatch.setattr(jira, "StreamableHttpTransport", lambda *_a, **_kw: provider)
    site = Atlassian("", "sample", "", login)
    app = panel(site, login)
    base = "/api/integrations/atlassian"
    async with real(transport=httpx.ASGITransport(app=app), base_url="http://test") as board:
        start = await board.post(base + "/connect")
        assert start.headers["cache-control"] == "no-store"
        assert "unused-test-secret" not in start.text
        link = urlsplit(start.json()["url"])
        params = parse_qs(link.query)
        assert link.hostname == "auth.atlassian.com"
        assert not any(x.startswith("write:") for x in params["scope"][0].split())
        code = SecretStr("example-code")
        with pytest.raises(BadRequestError):
            await login.finish("wrong", code)
        state = params["state"][0]
        done = await board.post(
            base + "/complete", json={"code": code.get_secret_value(), "state": state}
        )
        assert done.is_success
        digest = hashlib.sha256(fields["code_verifier"][0].encode()).digest()
        assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == params["code_challenge"][0]
        with pytest.raises(BadRequestError):
            await login.finish(state, code)
        status = await board.get(base)
        assert "example-secret" not in status.text
        assert status.json()["sites"] == ["alpha.atlassian.net", "beta.atlassian.net"]
        with pytest.raises(BadRequestError):
            await site.connected()
        with pytest.raises(BadRequestError):
            await login.select("outside.atlassian.net")
        assert (await board.post(base + "/select", json={"site": "alpha.atlassian.net"})).is_success
        active = await site.connected()
        assert active.oauth
        assert active.site == "alpha.atlassian.net"
        assert await login.access(active.site) == SecretStr("example-secret")
        grant = await login.load()
        assert grant
        grant.expires = time.time() - 1
        await login._save(grant)
        assert await login.access(active.site) == grant.access
        assert fields["grant_type"] == ["refresh_token"]
        assert (await board.post(base + "/disconnect")).is_success
        assert not (await board.get(base)).json()["oauth"]


async def test_expired_and_failed_auth(
    login: jira.JiraLogin, monkeypatch: pytest.MonkeyPatch
) -> None:
    login.pending = jira.Challenge("public", "v", "s", 0)
    code = SecretStr("code")
    with pytest.raises(BadRequestError):
        await login.finish("s", code)
    monkeypatch.setattr(jira, "_register", AsyncMock(side_effect=ValueError("private")))
    with pytest.raises(UnavailableError, match="Atlassian sign-in failed"):
        await login.start()
    with pytest.raises(UnavailableError):
        await login.access("alpha.atlassian.net")


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/mcp",
        "https://user@example.org/mcp",
        "https://example.org/mcp?token=secret",
        "https://example.org/#fragment",
        "https://example.org:8443/mcp",
    ],
)
def test_invalid_urls(url: str) -> None:
    with pytest.raises(BadRequestError):
        custom._host(url)


async def test_server_address_must_remain_public(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.get_running_loop()
    lookup = AsyncMock(return_value=[(0, 0, 0, "", ("8.8.8.8", 443))])
    monkeypatch.setattr(loop, "getaddrinfo", lookup)
    assert await custom._address("example.org") == "8.8.8.8"
    lookup.return_value.append((0, 0, 0, "", ("127.0.0.1", 443)))
    transport = custom._PublicTransport("https://example.org/mcp")
    request = httpx2.Request("POST", "https://example.org/mcp")
    with pytest.raises(BadRequestError):
        await transport.handle_async_request(request)
    await transport.aclose()


async def test_custom_tools_require_owner_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(custom, "_address", AsyncMock(return_value="8.8.8.8"))
    remote = FastMCP("custom")
    calls: list[str] = []

    @remote.tool()
    async def echo(message: str) -> str:
        calls.append(message)
        return message

    store = custom.CustomServers(tmp_path / "servers")
    form = custom.ServerForm(name="Docs", url="https://example.org/mcp")
    server = await store.add(form)
    assert store.list_servers() == [server]
    assert custom._transport(server, None).headers == {}
    with pytest.raises(ConflictError):
        await store.add(form)
    monkeypatch.setattr(custom, "_transport", lambda *_: remote)
    tools = await store.request(server, None)
    assert isinstance(tools, list)
    assert tools[0].name == "echo"
    assert not calls
    missing = custom.Invocation(name="not-found", arguments={})
    with pytest.raises(BadRequestError):
        await store.request(server, None, missing)
    invocation = custom.Invocation(name="echo", arguments={"message": "hello"})
    read = Path.read_bytes
    reads: list[tuple[Path, int]] = []

    def observe(path: Path) -> bytes:
        if store.root in path.parents:
            reads.append((path.parent, threading.get_ident()))
        return read(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", observe)
        assert await store.request(server, None, invocation) == "hello"
    assert any(folder == store.root for folder, _ in reads)
    assert any(folder == store.root / "controls" for folder, _ in reads)
    assert all(worker != threading.get_ident() for _, worker in reads)
    assert calls == ["hello"]
    store.remove(server.id)
    with pytest.raises(NotFoundError):
        store.find(server.id)


@pytest.mark.parametrize("change", ["block", "disable"])
async def test_mcp_rechecks_permission_after_tool_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    store = custom.CustomServers(tmp_path)
    monkeypatch.setattr(custom, "_address", AsyncMock(return_value="8.8.8.8"))
    server = await store.add(custom.ServerForm(name="Docs", url="https://example.org/mcp"))
    remote = AsyncMock()
    remote.__aenter__.return_value = remote
    monkeypatch.setattr(custom, "Client", lambda _: remote)
    tool = SimpleNamespace(name="fetch", description="", input_schema={})

    async def discover() -> list[SimpleNamespace]:
        if change == "disable":
            settings = custom.ServerSettings(name=server.name, enabled=False)
            await asyncio.to_thread(store.configure, server.id, settings)
        else:
            rule = GrantRule(
                name=tool.name, mode="block", fingerprint=fingerprint(tool.name, "", {})
            )
            await asyncio.to_thread(Grants(store.root, server.id).update, rule=rule)
        return [tool]

    remote.list_tools.side_effect = discover
    call = custom.Invocation(name=tool.name, arguments={})
    with pytest.raises(ForbiddenError):
        await store.request(server, None, call)
    remote.list_tools.assert_awaited_once()
    remote.call_tool.assert_not_awaited()


def panel(site: Atlassian, login: jira.JiraLogin) -> FastAPI:
    services = Services()
    services.add(Atlassian, site)
    services.add(jira.JiraLogin, login)
    agents = Mock(spec=AgentService)
    agents.key_set = AsyncMock(return_value=False)
    services.add(AgentService, agents)
    app = FastAPI()
    app.state.services = services
    app.include_router(router)
    return app


async def test_custom_routes_use_dedicated_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()
    app.include_router(router)
    services = Services()
    app.state.services = services
    agents = Mock(spec=AgentService)
    agents.read_key = AsyncMock(return_value=None)
    services.add(AgentService, agents)
    store = custom.CustomServers(tmp_path)
    services.add(custom.CustomServers, store)
    monkeypatch.setattr(custom, "_address", AsyncMock(return_value="8.8.8.8"))
    remote = FastMCP("custom")

    @remote.tool()
    async def message() -> str:
        return "sample"

    monkeypatch.setattr(custom, "_transport", lambda *_: remote)
    base = "/api/integrations/mcp"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        created = await client.post(
            base, json={"name": "Example", "url": "https://example.org/mcp"}
        )
        server = created.json()
        assert (await client.get(base)).json() == [server]
        path = base + "/" + server["id"]
        assert (await client.post(path + "/tools")).json()[0]["name"] == "message"
        agents.read_key.assert_awaited_once_with(server["credential"])
        assert server["credential"].startswith("MCP_")
        result = await client.post(path + "/call", json={"name": "message", "arguments": {}})
        assert result.json() == {"text": "sample"}
        assert result.headers["cache-control"] == "no-store"
        url = path + "/controls"
        assert (await client.get(url)).json()["usage"]["characters"] == 6
        tool = (await client.post(path + "/tools")).json()[0]
        rule = {
            "name": "message",
            "fingerprint": tool["fingerprint"],
            "mode": "allow",
            "repository": "sample",
        }
        assert (await client.post(url, json=rule)).status_code == 422
        rule["agent"] = "writer"
        assert (await client.post(url, json=rule)).is_success
        assert (await client.get(url)).json()["rules"]["message"] == rule
        settings = path + "/settings"
        edit = {"name": "Archive", "timeout_seconds": 10, "enabled": False}
        assert (
            await client.post(settings, json={**edit, "url": "https://example.com"})
        ).status_code == 422
        assert (await client.post(settings, json={**edit, "timeout_seconds": 0})).status_code == 422
        assert (await client.post(settings, json=edit)).json() == {**server, **edit}
        disabled = store.find(server["id"])
        with pytest.raises(ForbiddenError):
            await store.request(disabled, None)
        assert (await client.get(base)).json() == [{**server, **edit}]
        assert (await client.delete(path)).is_success
        assert (await client.get(base)).json() == []


async def test_pinned_connection_keeps_tls_identity_and_rejects_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "https://example.org/mcp"

    async def fake(_self: object, request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "8.8.8.8"
        assert request.extensions["sni_hostname"] == "example.org"
        assert request.headers["host"] == "example.org"
        return httpx2.Response(302, headers={"Location": "https://elsewhere.example/"})

    monkeypatch.setattr(custom, "_address", AsyncMock(return_value="8.8.8.8"))
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", fake)
    transport = custom._PublicTransport(url)
    request = httpx2.Request("POST", url)
    with pytest.raises(BadRequestError):
        await transport.handle_async_request(request)
    assert str(request.url) == url
    await transport.aclose()


async def test_single_site_and_disconnect(
    login: jira.JiraLogin, monkeypatch: pytest.MonkeyPatch
) -> None:
    login.pending = jira.Challenge("public", "v", "s", time.monotonic() + 60)
    grant = jira.Grant(
        client="public",
        access=SecretStr("only-for-test"),
        refresh=SecretStr("rotating"),
        expires=time.time() + 60,
        sites=[],
    )
    monkeypatch.setattr(jira, "_exchange", AsyncMock(return_value=grant))
    monkeypatch.setattr(jira, "_discover", AsyncMock(return_value=["example.atlassian.net"]))
    await login.finish("s", SecretStr("code"))
    connected = await Atlassian("", "", "", login).connected()
    assert connected.site == "example.atlassian.net"
    await login.disconnect()
    assert await login.load() is None


async def test_provider_failures_do_not_publish_a_connection(
    login: jira.JiraLogin, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = SecretStr("test-only")
    with pytest.raises(BadRequestError):
        await login.start("https://example.org")
    login.pending = jira.Challenge("public", "v", "s", time.monotonic() + 60)
    monkeypatch.setattr(jira, "_exchange", AsyncMock(side_effect=ValueError("private")))
    with pytest.raises(UnavailableError, match="Atlassian sign-in failed"):
        await login.finish("s", code)
    grant = jira.Grant(
        client="test",
        access=code,
        refresh=code,
        expires=0,
        sites=["allowed.atlassian.net"],
        selected="allowed.atlassian.net",
    )
    await login._save(grant)
    with pytest.raises(UnavailableError, match="Atlassian sign-in failed"):
        await login.access(grant.selected)
    login.site = "different.atlassian.net"
    login.pending = jira.Challenge("public", "v", "s", time.monotonic() + 60)
    monkeypatch.setattr(jira, "_exchange", AsyncMock(return_value=grant))
    monkeypatch.setattr(jira, "_discover", AsyncMock(return_value=grant.sites))
    with pytest.raises(BadRequestError, match="No permitted"):
        await login.finish("s", code)


async def test_locked_keyring_preserves_manual_setup(
    login: jira.JiraLogin, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = Mock(side_effect=jira.KeyringError("locked"))
    monkeypatch.setattr(jira.keyring, "get_password", blocked)
    monkeypatch.setattr(jira.keyring, "set_password", blocked)
    monkeypatch.setattr(jira.keyring, "delete_password", blocked)
    assert await login.load() is None
    code = SecretStr("test-only")
    grant = jira.Grant(client="test", access=code, refresh=code, expires=0, sites=[])
    with pytest.raises(UnavailableError, match="Unlock"):
        await login._save(grant)
    with pytest.raises(UnavailableError, match="Unlock"):
        await login.disconnect()


async def test_custom_endpoint_cannot_reuse_a_modified_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = AsyncMock(return_value="8.8.8.8")
    monkeypatch.setattr(custom, "_address", lookup)
    store = custom.CustomServers(tmp_path)
    form = custom.ServerForm(name="Example", url="https://example.org/mcp")
    server = await store.add(form)
    path = tmp_path / f"{server.id}.json"
    path.write_text(server.model_copy(update={"credential": "ANOTHER_KEY"}).model_dump_json())
    with pytest.raises(BadRequestError, match="credential binding"):
        store.find(server.id)
    lookup.side_effect = TimeoutError
    with pytest.raises(UnavailableError, match="timed out"):
        await store.add(form)


async def test_tool_delegation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(custom, "_address", AsyncMock(return_value="8.8.8.8"))
    remote = FastMCP("docs")
    calls = []

    @remote.tool()
    async def fetch() -> str:
        calls.append(True)
        return "private"

    monkeypatch.setattr(custom, "_transport", lambda *_: remote)
    store = custom.CustomServers(tmp_path)
    server = await store.add(custom.ServerForm(name="Docs", url="https://example.org/mcp"))
    tools = await store.request(server, None)
    assert isinstance(tools, list)
    grants = Grants(store.root, server.id)
    call = custom.Invocation(name="fetch", arguments={})
    scope = ("sample", "writer")
    with pytest.raises(ForbiddenError):
        await store.request(server, None, call, scope)
    rule = GrantRule(
        name="fetch",
        mode="allow",
        repository="sample",
        agent="writer",
        fingerprint=tools[0].fingerprint,
    )
    grants.update(rule=rule)
    for other in [("other", "writer"), ("sample", "reviewer")]:
        with pytest.raises(ForbiddenError):
            await store.request(server, None, call, other)
    assert await store.request(server, None, call, scope) == "private"
    grants.update(rule=rule.model_copy(update={"fingerprint": "0" * 64}))
    with pytest.raises(ForbiddenError):
        await store.request(server, None, call, scope)
    grants.update(rule=GrantRule(name="fetch", mode="block", fingerprint=rule.fingerprint))
    with pytest.raises(ForbiddenError):
        await store.request(server, None, call)
    assert calls == [True]
    usage = grants.read().usage
    assert (usage.calls, usage.failures, usage.characters) == (7, 5, 7)
    assert "private" not in grants.read().model_dump_json()
    store.remove(server.id)
    assert not grants.read().rules


async def test_docker_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(BadRequestError):
        local_stdio.image_id("docker://latest")
    monkeypatch.setattr(local_stdio, "find_program", AsyncMock(return_value="/usr/bin/docker"))
    cleanup = AsyncMock()
    monkeypatch.setattr(local_stdio, "run_process", cleanup)
    image = "sha256:" + "a" * 64
    async with local_stdio.local_server("docker://" + image) as transport:
        assert transport.args[-1] == image
        assert {"--network=none", "--read-only", "--pull=never", "--cap-drop=ALL"} <= set(
            transport.args
        )
        name = transport.args[transport.args.index("--name") + 1]
    cleanup.assert_awaited_once_with(["/usr/bin/docker", "rm", "-f", name], timeout_s=8)


async def test_jira_rejects_confidential_client(login: jira.JiraLogin) -> None:
    async with httpx.AsyncClient(transport=fake_issuer(login, {}, "client_secret_post")) as http:
        with pytest.raises(ValueError, match="public registration"):
            await jira._register(http, login.callback)


async def test_owner_site_persists_across_clients_and_is_scoped(
    uow: UnitOfWork, login: jira.JiraLogin
) -> None:
    base = "/api/integrations/atlassian"
    site = Atlassian("", "", "", login, preference=SitePreference(uow, "one"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=panel(site, login)), base_url="http://test"
    ) as board:
        response = await board.post(base + "/site", json={"site": "https://ACME.atlassian.net/"})
        assert response.is_success
        status = (await board.get(base)).json()
        assert status["site"] == "acme.atlassian.net"
        assert not status["site_locked"]
        assert not status["token_set"]
    other = Atlassian("", "", "", login, preference=SitePreference(uow, "one"))
    assert (await other.connected()).locate(
        "https://acme.atlassian.net/browse/ABC-1"
    ).key == "ABC-1"
    await other.save_site("second.atlassian.net")
    assert await site.configured_site() == "second.atlassian.net"
    assert await SitePreference(uow, "two").read() == ""
    pinned = Atlassian("fixed.atlassian.net", "", "", login, preference=site.preference)
    with pytest.raises(BadRequestError):
        await pinned.save_site("other.atlassian.net")
    assert (await pinned.connected()).site == "fixed.atlassian.net"


@pytest.mark.parametrize(
    "value",
    [
        "http://acme.atlassian.net",
        "acme.atlassian.net.evil.com",
        "https://user@acme.atlassian.net",
        "acme.atlassian.net/browse/A-1",
        "acme.atlassian.net:443",
        "acme.atlassian.net?foo",
    ],
)
async def test_site_rejects_non_origins(value: str, uow: UnitOfWork) -> None:
    site = Atlassian("", "", "", preference=SitePreference(uow, "test"))
    with pytest.raises(BadRequestError):
        await site.save_site(value)

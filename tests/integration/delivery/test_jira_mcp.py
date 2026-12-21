"""Exercise both MCP connections with an in-process Atlassian stand-in."""

from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI
from fastmcp import FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.dependencies import get_http_headers
from fastmcp.utilities.tests import asgi_server
from pydantic import SecretStr

from code_factory.agents.service import AgentService
from code_factory.delivery.module import module
from code_factory.delivery.routes import router
from code_factory.platform.errors import BadRequestError, UnavailableError
from code_factory.platform.mcp.atlassian import MAX_TEXT, Atlassian
from code_factory.platform.mcp.custom import CustomServers, ServerForm
from code_factory.platform.mcp.grants import GrantRule, Grants
from code_factory.platform.services import Services
from code_factory.runs.service import RunService
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService
from mcp_support import OWNER, call, run_actor

HOST = "acme.atlassian.net"
JIRA = f"https://{HOST}/browse/APP-42"
PAGE = f"https://{HOST}/wiki/spaces/ENG/pages/777/API"
TOOL = "get_atlassian_document"
SITE = Atlassian(HOST, "sample", "")
TOKEN = SecretStr("test-only")


@pytest.fixture
def services(tickets: TicketService) -> Services:
    registry = Services()
    registry.add(TicketService, tickets)
    registry.add(Atlassian, SITE)
    agents = Mock(spec=AgentService)
    agents.read_key = AsyncMock(return_value=TOKEN)
    registry.add(AgentService, agents)
    return registry


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> FastMCP:
    remote = FastMCP("local-atlassian")
    monkeypatch.setattr(Atlassian, "transport", lambda _self, _token: remote)
    return remote


async def test_owner_reads_jira_over_mcp(services: Services, provider: FastMCP) -> None:
    @provider.tool(name="getJiraIssue")
    async def jira(cloudId: str, issueIdOrKey: str) -> dict[str, str]:  # noqa: N803
        return {"site": cloudId, "issue": issueIdOrKey, "status": "Ready"}

    result = await call(services, [module], OWNER, TOOL, url=JIRA + "?view=1")
    assert result.ok, result.text
    assert result.data["key"] == "APP-42"
    assert "Ready" in result.data["text"]
    assert HOST in result.data["text"]
    assert not result.data["truncated"]


async def test_run_reads_only_linked_confluence_page(services: Services, provider: FastMCP) -> None:
    @provider.tool(name="getConfluenceContent")
    async def content(cloudId: str, contentId: str, detail: str, content_format: str) -> str:  # noqa: N803
        return f"{cloudId} {contentId} {detail} {content_format} " + "x" * MAX_TEXT

    ticket = await services.get(TicketService).create(
        NewTicket(
            repository="sample",
            title="Work",
            description=f"See https://bad.example and [spec]({PAGE})",
        ),
        by="owner:test",
    )
    actor = run_actor("build", ticket.id)
    result = await call(services, [module], actor, TOOL, url=PAGE)
    assert result.ok, result.text
    assert result.data["text"].startswith(f"{HOST} 777 full markdown")
    assert len(result.data["text"]) == MAX_TEXT
    assert result.data["truncated"]
    assert not (await call(services, [module], actor, TOOL, url=PAGE.replace("777", "77"))).ok
    assert not (await call(services, [module], actor, TOOL, url=PAGE, ticket_id="CF-999999")).ok
    services.add(Atlassian, Atlassian(HOST, "different", ""))
    assert not (await call(services, [module], actor, TOOL, url=PAGE)).ok


@pytest.mark.parametrize(
    "url",
    [
        "https://acme.atlassian.net.bad/browse/APP-42",
        "http://acme.atlassian.net/browse/APP-42",
        "https://[",
        "https://acme.atlassian.net/wiki/pages/not-a-number",
    ],
)
async def test_invalid_locators_never_fetch(services: Services, url: str) -> None:
    assert not (await call(services, [module], OWNER, TOOL, url=url)).ok
    assert not (
        await call(services, [module], OWNER, TOOL, url=JIRA, tool_name="updateJiraIssue")
    ).ok


async def test_error_does_not_relay_remote_content(services: Services, provider: FastMCP) -> None:
    @provider.tool(name="getJiraIssue")
    async def jira(cloudId: str, issueIdOrKey: str) -> str:  # noqa: N803, ARG001
        raise ValueError("private upstream detail")

    result = await call(services, [module], OWNER, TOOL, url=JIRA)
    assert not result.ok
    assert "private" not in result.text
    assert "Atlassian MCP read failed" in result.text
    services.add(Atlassian, Atlassian("", "", ""))
    assert not (await call(services, [module], OWNER, TOOL, url=JIRA)).ok


def test_credentials_only_go_to_atlassian_mcp() -> None:
    transport = SITE.transport(TOKEN)
    assert str(transport.url) == "https://mcp.atlassian.com/v2/mcp?tools=all"
    assert transport.headers == {"Authorization": "Bearer test-only"}
    personal = Atlassian(HOST, "sample", "me@example.org").transport(TOKEN)
    assert personal.headers["Authorization"].startswith("Basic ")


async def test_streamable_http_sends_only_the_read_request(
    services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FastMCP("Atlassian fixture")
    reads: list[tuple[str, str, str]] = []

    @provider.tool(name="getJiraIssue")
    async def jira(cloudId: str, issueIdOrKey: str) -> str:  # noqa: N803
        reads.append((cloudId, issueIdOrKey, get_http_headers(include_all=True)["authorization"]))
        return "sample issue"

    async with asgi_server(provider) as server:
        monkeypatch.setattr(
            "code_factory.platform.mcp.atlassian.StreamableHttpTransport",
            partial(StreamableHttpTransport, httpx_client_factory=server.http_client),
        )
        monkeypatch.setattr(
            "code_factory.platform.mcp.atlassian.ENDPOINT", server.url + "?tools=all"
        )
        result = await call(services, [module], OWNER, TOOL, url=JIRA)
    assert result.ok, result.text
    assert result.data["text"] == "sample issue"
    assert reads == [(HOST, "APP-42", "Bearer test-only")]


async def test_missing_credential_requires_setup(services: Services) -> None:
    agents = Mock(spec=AgentService)
    agents.read_key = AsyncMock(return_value=None)
    services.add(AgentService, agents)
    result = await call(services, [module], OWNER, TOOL, url=PAGE)
    assert not result.ok
    assert "ATLASSIAN_MCP_TOKEN" in result.text


async def test_board_mcp_panel(services: Services, provider: FastMCP) -> None:
    @provider.tool(name="getJiraIssue")
    async def jira(cloudId: str, issueIdOrKey: str) -> str:  # noqa: N803, ARG001
        return "issue body"

    @provider.tool(name="updateJiraIssue")
    async def write() -> str:
        raise AssertionError("must never run")

    app = FastAPI()
    app.state.services = services
    app.include_router(router)
    base = "/api/integrations/atlassian"
    agents = services.get(AgentService)
    assert isinstance(agents, Mock)
    agents.key_set = AsyncMock(return_value=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        status = await client.get(base)
        assert status.json() == {
            "site": HOST,
            "site_locked": True,
            "repository": "sample",
            "token_set": True,
            "personal": False,
            "oauth": False,
            "sites": [],
        }
        assert (await client.post(base + "/check")).json() == ["getJiraIssue"]
        preview = await client.post(base + "/preview", json={"url": JIRA})
        assert preview.headers["cache-control"] == "no-store"
        assert preview.json() == {
            "kind": "jira",
            "key": "APP-42",
            "text": "issue body",
            "truncated": False,
        }
        assert (
            await client.post(base + "/preview", json={"url": JIRA, "tool": "write"})
        ).status_code == 422


async def test_discovery_errors_hide_upstream_details(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object) -> None:
        raise RuntimeError("private detail")

    monkeypatch.setattr(Atlassian, "transport", fail)
    with pytest.raises(UnavailableError, match="Could not list") as error:
        await SITE.discover(TOKEN)
    assert "private" not in str(error.value)
    invalid = Atlassian("invalid", "", "")
    with pytest.raises(BadRequestError):
        invalid.validate_site()


async def test_run_lists_only_exact_grants(tmp_path: Path, services: Services) -> None:
    registry = CustomServers(tmp_path)
    item = await registry.add(ServerForm(name="Local", url="docker://sha256:" + "a" * 64))
    services.add(CustomServers, registry)
    runs = Mock(spec=RunService)
    active = Mock(repository="sample", agent="writer", stage="build", exit_code=None)
    runs.get = AsyncMock(return_value=active)
    services.add(RunService, runs)
    actor = run_actor("build", "CF-1")
    tool = "run_mcp_tool"
    assert (await call(services, [module], actor, tool)).data == {"tools": []}
    Grants(registry.root, item.id).update(
        rule=GrantRule(
            name="fetch", mode="allow", agent="writer", repository="sample", fingerprint="a" * 64
        )
    )
    assert (await call(services, [module], actor, tool)).data == {
        "tools": [{"server": item.id, "name": "Local", "tool": "fetch"}]
    }
    active.agent = "reviewer"
    assert (await call(services, [module], actor, tool)).data == {"tools": []}
    active.exit_code = 0
    assert not (await call(services, [module], actor, tool)).ok

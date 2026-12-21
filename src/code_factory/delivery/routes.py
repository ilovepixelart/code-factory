"""Merging a ticket's pull request from the board."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from code_factory.agents.service import AgentService
from code_factory.delivery.service import DeliveryService
from code_factory.delivery.service.atlassian import (
    CREDENTIAL_NAME,
    Context,
    credential,
    read_document,
)
from code_factory.platform.errors import ConflictError
from code_factory.platform.mcp.atlassian import Atlassian
from code_factory.platform.mcp.custom import (
    CustomServers,
    Invocation,
    RemoteTool,
    Server,
    ServerForm,
    ServerSettings,
)
from code_factory.platform.mcp.grants import Decisions, GrantRule, Grants
from code_factory.platform.mcp.jira_login import JiraLogin
from code_factory.platform.web.dependencies import service_of
from code_factory.platform.web.errors import problem_doc
from code_factory.tickets.service import TicketService
from code_factory.undo.models import Changed

router = APIRouter(prefix="/api", tags=["delivery"])

DeliveryDep = Annotated[DeliveryService, Depends(service_of(DeliveryService))]
TicketsDep = Annotated[TicketService, Depends(service_of(TicketService))]


class MergeApproval(BaseModel):
    """The pull commit the owner saw on the ticket or in the Inbox."""

    model_config = ConfigDict(extra="forbid")
    expected_head: str


@router.post(
    "/tickets/{repository}/{ticket_id}/merge",
    summary="Merge the ticket's pull request at the head the board shipped",
    responses={
        404: problem_doc("No such ticket."),
        409: problem_doc("Not ready to merge, or GitHub refused it, with why."),
    },
)
async def merge(
    repository: str,
    ticket_id: str,
    delivery: DeliveryDep,
    tickets: TicketsDep,
    body: MergeApproval | None = None,
) -> Changed:
    """Every guard on the same head; never forced."""
    ticket = await tickets.locate(repository, ticket_id)
    merged = await delivery.merge(
        str(ticket.id),
        by="owner:owner",
        expected_head=body.expected_head if body is not None else "",
    )
    return Changed(notice=f"Merged {merged.url}", undo=None)


@router.post(
    "/tickets/{repository}/{ticket_id}/ship",
    summary="Ship the ticket's branch again after a failed ship",
    responses={
        404: problem_doc("No such ticket."),
        409: problem_doc("The ship failed again, or the branch cannot ship, with why."),
    },
)
async def ship(
    repository: str, ticket_id: str, delivery: DeliveryDep, tickets: TicketsDep
) -> Changed:
    """The owner's retry: a recorded failure of the head no longer holds it."""
    ticket = await tickets.locate(repository, ticket_id)
    shipped = await delivery.ship(str(ticket.id), retry=True)
    if not shipped.shipped and not shipped.url:
        msg = f"{ticket.id} did not ship: {shipped.reason}"
        raise ConflictError(msg)
    return Changed(notice=f"Shipped {shipped.url}", undo=None)


SiteDep = Annotated[Atlassian, Depends(service_of(Atlassian))]
AgentsDep = Annotated[AgentService, Depends(service_of(AgentService))]


class McpStatus(BaseModel):
    """Local installation information, without the secret or account address."""

    site: str
    repository: str
    personal: bool
    token_set: bool
    oauth: bool
    sites: list[str]
    site_locked: bool


class PreviewRequest(BaseModel):
    """One link for the configured Atlassian site."""

    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)


@router.get("/integrations/atlassian", summary="Read local Atlassian MCP settings")
async def mcp_status(site: SiteDep, agents: AgentsDep) -> McpStatus:
    """Opening the panel never contacts the provider."""
    grant = await site.login.load() if site.login else None
    return McpStatus(
        site=grant.selected if grant else await site.configured_site(),
        repository=site.repository,
        personal=not grant and bool(site.email),
        token_set=bool(grant) or await agents.key_set(CREDENTIAL_NAME),
        oauth=bool(grant),
        sites=grant.sites if grant else [],
        site_locked=bool(site.site),
    )


@router.post("/integrations/atlassian/check", summary="Discover available Atlassian read tools")
async def check_mcp(site: SiteDep, agents: AgentsDep) -> list[str]:
    """Validate the site before sending the credential to Atlassian MCP."""
    site = await site.connected()
    site.validate_site()
    return await site.discover(await credential(site, agents))


@router.post("/integrations/atlassian/preview", summary="Preview an Atlassian document as owner")
async def preview_mcp(
    body: PreviewRequest, site: SiteDep, agents: AgentsDep, response: Response
) -> Context:
    """Accept only the configured site, and keep document text out of browser caches."""
    response.headers["Cache-Control"] = "no-store"
    site = await site.connected()
    return await read_document(site, site.locate(body.url), agents)


LoginDep = Annotated[JiraLogin, Depends(service_of(JiraLogin))]


class Authorization(BaseModel):
    """One short-lived callback, bound to the initiating browser."""

    model_config = ConfigDict(extra="forbid")
    state: str = Field(min_length=1, max_length=128)
    code: SecretStr = Field(min_length=1, max_length=8192)


class SiteSelection(BaseModel):
    """An installation-approved site."""

    model_config = ConfigDict(extra="forbid")
    site: str = Field(min_length=1, max_length=255)


@router.post("/integrations/atlassian/connect")
async def connect_atlassian(
    login: LoginDep, request: Request, response: Response
) -> dict[str, str]:
    """Start an OAuth code flow without exposing the PKCE verifier."""
    response.headers["Cache-Control"] = "no-store"
    return {"url": await login.start(request.headers.get("origin", ""))}


@router.post("/integrations/atlassian/complete")
async def complete_atlassian(body: Authorization, login: LoginDep, site: SiteDep) -> Changed:
    """Exchange the single-use browser callback for an OS-stored grant."""
    await login.finish(body.state, body.code, preferred=await site.configured_site())
    return Changed(notice="Atlassian connected", undo=None)


@router.post("/integrations/atlassian/site")
async def save_atlassian_site(body: SiteSelection, site: SiteDep) -> Changed:
    """Save the manual site for the local Factory profile."""
    await site.save_site(body.site)
    return Changed(notice="Jira site saved", undo=None)


@router.post("/integrations/atlassian/select")
async def select_atlassian(body: SiteSelection, login: LoginDep) -> Changed:
    """Choose one of the sites returned by Atlassian."""
    await login.select(body.site)
    return Changed(notice="Site selected", undo=None)


@router.post("/integrations/atlassian/disconnect")
async def disconnect_atlassian(login: LoginDep) -> Changed:
    """Forget local OAuth credentials, preserving any manual configuration."""
    await login.disconnect()
    return Changed(notice="Atlassian disconnected", undo=None)


CustomDep = Annotated[CustomServers, Depends(service_of(CustomServers))]


@router.get("/integrations/mcp")
async def list_mcp_servers(servers: CustomDep) -> list[Server]:
    """List the owner's registered custom endpoints."""
    return servers.list_servers()


@router.post("/integrations/mcp")
async def add_mcp_server(body: ServerForm, servers: CustomDep) -> Server:
    """Save a public HTTPS endpoint without giving agent runs access."""
    return await servers.add(body)


@router.post("/integrations/mcp/{server_id}/settings")
def configure_mcp_server(server_id: str, body: ServerSettings, servers: CustomDep) -> Server:
    """Enable, disable or edit a server without moving its credentials."""
    return servers.configure(server_id, body)


@router.delete("/integrations/mcp/{server_id}")
async def remove_mcp_server(server_id: str, servers: CustomDep) -> Changed:
    """Unregister a custom server."""
    servers.remove(server_id)
    return Changed(notice="Removed MCP server", undo=None)


@router.post("/integrations/mcp/{server_id}/tools")
async def inspect_mcp_server(
    server_id: str, servers: CustomDep, agents: AgentsDep
) -> list[RemoteTool]:
    """List available tools. Do not call them."""
    server = servers.find(server_id)
    tools = await servers.request(server, await agents.read_key(server.credential))
    if isinstance(tools, str):
        raise TypeError
    return tools


@router.post("/integrations/mcp/{server_id}/call")
async def call_mcp_server(
    server_id: str, body: Invocation, servers: CustomDep, agents: AgentsDep, response: Response
) -> dict[str, str]:
    """Invoke the single tool selected by the owner."""
    response.headers["Cache-Control"] = "no-store"
    server = servers.find(server_id)
    result = await servers.request(server, await agents.read_key(server.credential), body)
    return {"text": str(result)}


@router.get("/integrations/mcp/{server_id}/controls")
def mcp_controls(server_id: str, servers: CustomDep) -> Decisions:
    """Owner decisions and aggregate usage without payloads."""
    servers.find(server_id)
    return Grants(servers.root, server_id).read()


@router.post("/integrations/mcp/{server_id}/controls")
def mcp_grant(server_id: str, body: GrantRule, servers: CustomDep) -> Changed:
    """Store a decision for the exact tool definition reviewed."""
    servers.find(server_id)
    Grants(servers.root, server_id).update(rule=body)
    return Changed(notice="Tool permission saved", undo=None)

"""Merging a ticket's pull request from the board."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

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


class PreviewRequest(BaseModel):
    """One link for the configured Atlassian site."""

    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)


@router.get("/integrations/atlassian", summary="Read local Atlassian MCP settings")
async def mcp_status(site: SiteDep, agents: AgentsDep) -> McpStatus:
    """Opening the panel never contacts the provider."""
    return McpStatus(
        site=site.site,
        repository=site.repository,
        personal=bool(site.email),
        token_set=await agents.key_set(CREDENTIAL_NAME),
    )


@router.post("/integrations/atlassian/check", summary="Discover available Atlassian read tools")
async def check_mcp(site: SiteDep, agents: AgentsDep) -> list[str]:
    """Validate the site before sending the credential to Atlassian MCP."""
    site.validate_site()
    return await site.discover(await credential(agents))


@router.post("/integrations/atlassian/preview", summary="Preview an Atlassian document as owner")
async def preview_mcp(
    body: PreviewRequest, site: SiteDep, agents: AgentsDep, response: Response
) -> Context:
    """Accept only the configured site, and keep document text out of browser caches."""
    response.headers["Cache-Control"] = "no-store"
    return await read_document(site, site.locate(body.url), agents)

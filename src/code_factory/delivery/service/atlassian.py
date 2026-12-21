"""Read-only Atlassian operations shared by the board and scoped MCP tools."""

from pydantic import BaseModel, SecretStr

from code_factory.agents.service import AgentService
from code_factory.delivery.repository import DeliveryRepository
from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import UnavailableError
from code_factory.platform.mcp.atlassian import MAX_TEXT, Atlassian, Document

CREDENTIAL_NAME = "ATLASSIAN_MCP_TOKEN"


class SitePreference:
    """One Factory's site, shared between its board and MCP processes."""

    def __init__(self, uow: UnitOfWork, profile: str) -> None:
        self._uow = uow
        self._profile = profile

    async def read(self) -> str:
        """Read the configured hostname."""
        async with self._uow() as session:
            return await DeliveryRepository(session).atlassian_site(self._profile)

    async def save(self, hostname: str) -> None:
        """Save a validated hostname."""
        async with self._uow() as session:
            await DeliveryRepository(session).save_atlassian_site(self._profile, hostname)


class Context(BaseModel):
    """A bounded external document."""

    kind: str
    key: str
    text: str
    truncated: bool


async def credential(site: Atlassian, agents: AgentService) -> SecretStr:
    """Resolve the secret on the server only."""
    if site.oauth and site.login:
        return await site.login.access(site.site)
    token = await agents.read_key(CREDENTIAL_NAME)
    if token is None:
        raise UnavailableError("Set ATLASSIAN_MCP_TOKEN in the Factory credential store.")
    return token


async def read_document(site: Atlassian, document: Document, agents: AgentService) -> Context:
    """Read an authorized locator with the same output limit on both surfaces."""
    text = await site.fetch(document, await credential(site, agents))
    return Context(
        kind=document.kind,
        key=document.key,
        text=text[:MAX_TEXT],
        truncated=len(text) > MAX_TEXT,
    )

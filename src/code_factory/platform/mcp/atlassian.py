"""Outbound, read-only Atlassian Cloud MCP client."""

import asyncio
import base64
import json
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from pydantic import SecretStr

from code_factory.platform.errors import BadRequestError, UnavailableError
from code_factory.platform.mcp.jira_login import ENDPOINT, JiraLogin

MAX_TEXT = 12000
_MAX_LABEL = 63
_SITE = re.compile(r"[a-z0-9][a-z0-9-]*\.atlassian\.net")
_ISSUE = re.compile(r"/browse/([A-Z][A-Z0-9_]*-[1-9]\d*)/?", re.ASCII)
_PAGE = re.compile(r"/wiki/(?:spaces/[^/]+/)?pages/([1-9]\d*)(?:/.*)?", re.ASCII)


@dataclass(frozen=True)
class Document:
    """A canonical locator, never an endpoint supplied to the transport."""

    host: str
    kind: str
    key: str

    def arguments(self) -> tuple[str, dict[str, str]]:
        """Map a locator to one read operation with fixed parameters."""
        if self.kind == "jira":
            return "getJiraIssue", {"cloudId": self.host, "issueIdOrKey": self.key}
        return "getConfluenceContent", {
            "cloudId": self.host,
            "contentId": self.key,
            "detail": "full",
            "content_format": "markdown",
        }


class SiteStore(Protocol):
    """The non-secret host preference for the current credential profile."""

    async def read(self) -> str:
        """Read the configured hostname."""
        ...

    async def save(self, hostname: str) -> None:
        """Save a validated hostname."""
        ...


def site_hostname(value: str) -> str:
    """Accept only an origin, never an arbitrary transport URL or an issue link."""
    host = value.strip().lower().removeprefix("https://").removesuffix("/")
    if (
        not _SITE.fullmatch(host)
        or len(host.split(".")[0]) > _MAX_LABEL
        or host.endswith("-.atlassian.net")
    ):
        raise BadRequestError("Enter a Jira site URL such as https://acme.atlassian.net.")
    return host


@dataclass(frozen=True)
class Atlassian:
    """An installation pin takes precedence over the owner preference."""

    site: str
    repository: str
    email: str
    login: JiraLogin | None = None
    oauth: bool = False
    preference: SiteStore | None = None

    async def configured_site(self) -> str:
        """Read through to the database so changes apply without a restart."""
        if self.site or not self.preference:
            return self.site
        return await self.preference.read()

    async def save_site(self, value: str) -> None:
        """An owner may change the manual site, never a pin or an OAuth grant."""
        if self.site or not self.preference:
            raise BadRequestError("This site's hostname is managed by the installation.")
        if self.login and await self.login.load():
            raise BadRequestError("Choose one of your authorized Atlassian sites.")
        await self.preference.save(site_hostname(value))

    async def connected(self) -> Atlassian:
        """Resolve the approved OAuth site without expanding repository permissions."""
        grant = await self.login.load() if self.login else None
        if not grant:
            return Atlassian(
                await self.configured_site(),
                self.repository,
                self.email,
                self.login,
                oauth=self.oauth,
                preference=self.preference,
            )
        if not grant.selected or (self.site and self.site != grant.selected):
            raise BadRequestError("Select a permitted site in Agents → MCP.")
        return Atlassian(grant.selected, self.repository, "", self.login, oauth=True)

    def validate_site(self) -> None:
        """Require a valid Atlassian Cloud hostname."""
        if not self.site:
            raise UnavailableError("Set the Jira site URL in Agents → MCP.")
        if not _SITE.fullmatch(self.site):
            raise BadRequestError("Use a hostname such as acme.atlassian.net.")

    def locate(self, url: str) -> Document:
        """Accept only canonical issue and page paths on the configured site."""
        self.validate_site()
        try:
            parts = urlsplit(url)
        except ValueError as error:
            raise BadRequestError("Invalid Atlassian URL.") from error
        if parts.scheme == "https" and parts.netloc == self.site:
            if issue := _ISSUE.fullmatch(parts.path):
                return Document(self.site, "jira", issue[1])
            if page := _PAGE.fullmatch(parts.path):
                return Document(self.site, "confluence", page[1])
        raise BadRequestError(
            "Use the configured site and a /browse/KEY-1 or /wiki/spaces/SPACE/pages/123 link."
        )

    def transport(self, token: SecretStr) -> StreamableHttpTransport:
        """Authenticate at the fixed Atlassian MCP endpoint."""
        secret = token.get_secret_value()
        if self.email:
            pair = base64.b64encode(f"{self.email}:{secret}".encode()).decode("ascii")
            header = f"Basic {pair}"
        else:
            header = f"Bearer {secret}"
        return StreamableHttpTransport(ENDPOINT, headers={"Authorization": header})

    async def discover(self, token: SecretStr) -> list[str]:
        """Return only supported read operations, without invoking external tools."""
        try:
            async with asyncio.timeout(25), Client(self.transport(token)) as client:
                names = {tool.name for tool in await client.list_tools()}
        except Exception:  # noqa: BLE001  # never expose upstream details
            raise UnavailableError(
                "Could not list Atlassian tools. Check MCP access and credentials."
            ) from None
        return [name for name in ("getJiraIssue", "getConfluenceContent") if name in names]

    async def fetch(self, document: Document, token: SecretStr) -> str:
        """Use only named read operations. Never relay provider errors or credentials."""
        name, arguments = document.arguments()
        try:
            async with asyncio.timeout(25), Client(self.transport(token)) as client:
                result = await client.call_tool(name, arguments)
                text = "\n".join(item.text for item in result.content if item.type == "text")
                if text.strip():
                    return str(text)
                if result.structured_content is not None:
                    return json.dumps(result.structured_content, ensure_ascii=False)
        except Exception:  # noqa: BLE001  # provider and transport errors can contain private data
            raise UnavailableError(
                "Atlassian MCP read failed. Check the site, token, permissions and document."
            ) from None
        raise UnavailableError("Atlassian MCP returned no readable content.")

"""Owner-managed remote MCP servers. Never forward the board's request headers."""

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import os
import socket
import tempfile
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, override
from urllib.parse import urlsplit

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport
from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnavailableError,
)
from code_factory.platform.mcp.grants import Grants, Usage, fingerprint
from code_factory.platform.mcp.local_stdio import image_id, local_server

INVALID = "Enter a public HTTPS MCP URL without credentials, query or fragment."
LIMIT = 12000


class ServerSettings(BaseModel):
    """Custom endpoints are owner-supplied and contain no auth material."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    timeout_seconds: int = Field(default=25, ge=1, le=120, strict=True)


class ServerForm(ServerSettings):
    """A new connection has a fixed credential destination."""

    url: str = Field(min_length=1, max_length=512)


class Server(ServerForm):
    """Only the credential name is visible to the UI."""

    id: str
    credential: str


class RemoteTool(BaseModel):
    """Untrusted descriptions and schemas are display-only."""

    name: str
    description: str
    arguments: str
    fingerprint: str


class Invocation(BaseModel):
    """Every tool call needs its own explicit owner request."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=256)
    arguments: dict[str, Any]
    fingerprint: str = ""
    automatic: bool = False


def _host(url: str) -> str:
    try:
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.hostname is not None
            and parts.hostname != ""
            and parts.netloc == parts.hostname
            and parts.hostname.isascii()
            and not parts.query
            and not parts.fragment
            and not any(c in url for c in ("\\", "@", "?", "#", "%00"))
            and not any(c.isspace() for c in url)
            and httpx2.URL(url).host == parts.hostname
        ):
            return parts.hostname
    except ValueError, httpx2.InvalidURL:
        pass
    raise BadRequestError(INVALID)


async def _address(host: str) -> str:
    """Resolve once for each connection. Pin the actual TCP destination to a public IP."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise BadRequestError("The MCP host could not be resolved.") from None
    ips = [ipaddress.ip_address(str(row[4][0])) for row in found]
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
        raise BadRequestError(INVALID)
    return str(min(ips, key=lambda ip: ip.version))


class _PublicTransport(httpx2.AsyncHTTPTransport):
    """Retain the original TLS server name and HTTP Host while pinning the socket."""

    def __init__(self, url: str) -> None:
        super().__init__(trust_env=False)
        self.endpoint = httpx2.URL(url)

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.url != self.endpoint:
            raise BadRequestError("MCP redirects are disabled.")
        host = request.url.host
        original = request.url
        request.url = original.copy_with(host=await _address(host))
        request.extensions["sni_hostname"] = host
        try:
            response = await super().handle_async_request(request)
            if response.is_redirect:
                await response.aclose()
                raise BadRequestError("Use the final MCP URL without redirects.")
            return response
        finally:
            request.url = original


def _transport(server: Server, secret: SecretStr | None) -> StreamableHttpTransport:
    _host(server.url)

    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        **_options: object,
    ) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=_PublicTransport(server.url),
            headers=headers,
            auth=auth,
            timeout=timeout or 15,
            trust_env=False,
            follow_redirects=False,
        )

    headers = {"Authorization": "Bearer " + secret.get_secret_value()} if secret is not None else {}
    return StreamableHttpTransport(server.url, headers=headers, httpx_client_factory=factory)


@contextlib.asynccontextmanager
async def _connection(
    server: Server, token: SecretStr | None
) -> AsyncGenerator[StreamableHttpTransport | StdioTransport]:
    if server.url.startswith("docker://"):
        async with local_server(server.url) as transport:
            yield transport
    else:
        yield _transport(server, token)


class CustomServers:
    """Per-installation definitions outside project checkouts. No credential values on disk."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def list_servers(self) -> list[Server]:
        """Display definitions without resolving names or contacting third parties."""
        result = []
        for path in sorted(self.root.glob("*.json")):
            saved = Server.model_validate_json(path.read_bytes())
            expected = self._definition(
                ServerForm.model_validate(saved.model_dump(include=set(ServerForm.model_fields)))
            )
            if path.stem != expected.id or saved != expected:
                raise BadRequestError("The stored server does not match its credential binding.")
            result.append(saved)
        return result

    def find(self, server_id: str) -> Server:
        """Look up a local id without using request data as a filesystem path."""
        for server in self.list_servers():
            if server.id == server_id:
                return server
        raise NotFoundError("No such MCP server.")

    async def add(self, body: ServerForm) -> Server:
        """Preserve the full endpoint path and bind optional credentials to this endpoint."""
        if body.url.startswith("docker://"):
            image_id(body.url)
            return await asyncio.to_thread(self._store, body)
        try:
            async with asyncio.timeout(10):
                await _address(_host(body.url))
        except TimeoutError:
            raise UnavailableError("MCP host lookup timed out.") from None
        return await asyncio.to_thread(self._store, body)

    def _definition(self, body: ServerForm) -> Server:
        digest = hashlib.sha256(f"{self.root}:{body.url}".encode()).hexdigest()[:24]
        return Server(**body.model_dump(), id=digest, credential=f"MCP_{digest.upper()}_TOKEN")

    def _store(self, body: ServerForm) -> Server:
        server = self._definition(body)
        digest = server.id
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            with open(
                self.root / f"{digest}.json", "x", encoding="utf-8", opener=_private
            ) as stream:
                stream.write(server.model_dump_json())
        except FileExistsError:
            raise ConflictError("This MCP server is already registered.") from None
        return server

    def configure(self, server_id: str, body: ServerSettings) -> Server:
        """Keep credentials and grants bound to the original destination."""
        with FileLock(str(self.root / ".registry.lock"), timeout=4):
            current = self.find(server_id)
            updated = current.model_copy(update=body.model_dump())
            with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as out:
                out.write(updated.model_dump_json().encode())
            Path(out.name).replace(self.root / f"{current.id}.json")
            return updated

    def remove(self, server_id: str) -> None:
        """Leave separately managed OS credentials untouched."""
        with FileLock(str(self.root / ".registry.lock"), timeout=4):
            self.find(server_id)
            Grants(self.root, server_id).update(clear=True)
            (self.root / f"{server_id}.json").unlink()

    def _enabled(self, server_id: str) -> Server:
        server = self.find(server_id)
        if not server.enabled:
            raise ForbiddenError("Enable this MCP server before connecting.")
        return server

    async def request(
        self,
        server: Server,
        token: SecretStr | None,
        call: Invocation | None = None,
        scope: tuple[str, str] | None = None,
    ) -> list[RemoteTool] | str:
        """Tool discovery never invokes tools. Calls are limited to advertised operations."""
        server = await asyncio.to_thread(self._enabled, server.id)
        started = time.monotonic()
        stats = Usage(calls=1, failures=1)
        grants = Grants(self.root, server.id)
        try:
            async with (
                asyncio.timeout(server.timeout_seconds),
                _connection(server, token) as endpoint,
                Client(endpoint) as remote,
            ):
                tools = (await remote.list_tools())[:100]
                if call is None:
                    listed = [
                        RemoteTool(
                            name=t.name,
                            fingerprint=fingerprint(t.name, t.description or "", t.input_schema),
                            description=(t.description or "")[:600],
                            arguments=json.dumps(t.input_schema, ensure_ascii=False)[:4000],
                        )
                        for t in tools
                    ]
                    stats.failures = 0
                    return listed
                _listed(call.name, {t.name for t in tools})
                found = next(t for t in tools if t.name == call.name)
                digest = fingerprint(found.name, found.description or "", found.input_schema)
                _same(call.fingerprint, digest)

                def authorize() -> None:
                    # Recheck both files together after the remote discovery round trip.
                    grants.check(call.name, digest, scope, automatic=call.automatic)
                    self._enabled(server.id)

                await asyncio.to_thread(authorize)
                result = await remote.call_tool(call.name, call.arguments)
                text = "\n".join(i.text for i in result.content if i.type == "text")
                output = str(text or json.dumps(result.structured_content, ensure_ascii=False))[
                    :LIMIT
                ]
                stats.failures = 0
                stats.characters = len(output)
                return output
        except BadRequestError, ForbiddenError:
            raise
        except Exception:  # noqa: BLE001
            raise UnavailableError(
                "MCP request failed. Check the URL, credential and arguments."
            ) from None

        finally:
            stats.elapsed_ms = round((time.monotonic() - started) * 1000)
            with contextlib.suppress(OSError, TimeoutError, ValueError):
                await asyncio.to_thread(grants.update, usage=stats)


def _same(expected: str, actual: str) -> None:
    if expected and expected != actual:
        raise ForbiddenError("The tool definition changed. Inspect tools again.")


def _private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def _listed(name: str, names: set[str]) -> None:
    if name not in names:
        raise BadRequestError("Refresh the tool list and choose a listed tool.")

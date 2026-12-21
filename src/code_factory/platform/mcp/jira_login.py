"""Atlassian Cloud OAuth for the local owner. Credentials stay in the OS keyring."""

import asyncio
import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import keyring
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from keyring.errors import KeyringError, PasswordDeleteError
from pydantic import BaseModel, SecretStr

from code_factory.platform.errors import BadRequestError, UnavailableError

RESOURCE = "https://mcp.atlassian.com/v2/mcp"
ENDPOINT = RESOURCE + "?tools=all"
SCOPES = (
    "read:me read:account offline_access read:jira:agent-interface read:confluence:agent-interface"
)
AUTH = "https://auth.atlassian.com"
FAILED = "Atlassian sign-in failed. Check your organization's MCP access and reconnect."
EXPIRED = "This sign-in expired or was already used. Connect again."


@dataclass(frozen=True, repr=False)
class Challenge:
    """One short-lived, single-use PKCE exchange."""

    client: str
    verifier: str
    state: str
    expires: float
    callback: str = ""


class Grant(BaseModel):
    """Only serialized for the OS credential store."""

    client: str
    access: SecretStr
    refresh: SecretStr
    expires: float
    sites: list[str]
    selected: str = ""


def _check(response: httpx.Response) -> dict[str, Any]:
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise TypeError
    return data


async def _register(http: httpx.AsyncClient, callback: str) -> str:
    resource = _check(
        await http.get("https://mcp.atlassian.com/.well-known/oauth-protected-resource/v2/mcp")
    )
    issuer = resource["authorization_servers"][0]
    if resource["resource"] != RESOURCE or not issuer.startswith(AUTH + "/"):
        raise ValueError
    metadata = _check(
        await http.get(AUTH + "/.well-known/oauth-authorization-server" + urlsplit(issuer).path)
    )
    if (
        metadata["issuer"] != issuer
        or metadata["authorization_endpoint"] != AUTH + "/authorize"
        or metadata["token_endpoint"] != AUTH + "/oauth/token"
        or "S256" not in metadata["code_challenge_methods_supported"]
        or not metadata["registration_endpoint"].startswith(AUTH + "/")
    ):
        raise ValueError
    registered = _check(
        await http.post(
            metadata["registration_endpoint"],
            json={
                "client_name": "Code Factory",
                "redirect_uris": [callback],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
                "scope": SCOPES,
            },
        )
    )
    # Atlassian can issue an unused secret even for an explicit public registration.
    # Keep only the client ID. Never authenticate with or persist the returned secret.
    client = registered.get("client_id")
    if (
        not isinstance(client, str)
        or not client.strip()
        or registered.get("token_endpoint_auth_method") != "none"
        or registered.get("disabled")
        or registered.get("redirect_uris") != [callback]
    ):
        raise ValueError("Expected a public registration for the board callback.")
    return client


async def _exchange(client: str, **fields: str) -> Grant:
    async with httpx.AsyncClient(timeout=15) as http:
        data = _check(
            await http.post(
                AUTH + "/oauth/token",
                data={
                    "client_id": client,
                    "resource": RESOURCE,
                    **fields,
                },
            )
        )
    if set(data.get("scope", "").split()).difference(SCOPES.split()):
        raise ValueError
    return Grant(
        client=client,
        access=SecretStr(data["access_token"]),
        refresh=SecretStr(data.get("refresh_token", fields.get("refresh_token", ""))),
        expires=time.time() + int(data["expires_in"]),
        sites=[],
    )


def _sites(data: object) -> set[str]:
    if isinstance(data, list):
        return {host for item in data for host in _sites(item)}
    if not isinstance(data, dict):
        return set()
    url = data.get("url")
    if isinstance(url, str):
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.netloc.endswith(".atlassian.net")
            and parts.hostname == parts.netloc
        ):
            return {parts.netloc}
    return {
        host for key in ("resources", "data", "result", "sites") for host in _sites(data.get(key))
    }


async def _discover(access: SecretStr) -> list[str]:
    transport = StreamableHttpTransport(
        ENDPOINT, headers={"Authorization": "Bearer " + access.get_secret_value()}
    )
    async with asyncio.timeout(25), Client(transport) as client:
        reply = await client.call_tool("getAccessibleAtlassianResources", {})
        sites = _sites(reply.structured_content)
        for item in reply.content:
            if item.type == "text":
                try:
                    sites.update(_sites(json.loads(item.text)))
                except ValueError:
                    continue
        return sorted(sites)


class JiraLogin:
    """Connect through the board, then reuse the approved site across local Factory clients."""

    def __init__(self, installation: str, base_url: str, site: str) -> None:
        self.service = "code-factory-mcp-" + installation
        self.callback = base_url + "/agents?tab=mcp"
        self.site = site
        self.pending: Challenge | None = None
        self.lock = asyncio.Lock()

    async def start(self, origin: str = "") -> str:
        """Register a public client and bind its callback to the local board."""
        callback = origin + "/agents?tab=mcp" if origin else self.callback
        parts = urlsplit(callback)
        if (
            parts.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parts.scheme != "http"
            or parts.username is not None
            or parts.path != "/agents"
        ):
            raise BadRequestError("Connect from a loopback Factory board.")
        try:
            async with httpx.AsyncClient(timeout=15) as http:
                client = await _register(http, callback)
        except Exception:  # noqa: BLE001
            raise UnavailableError(
                "Atlassian sign-in failed before authorization. Factory could not register "
                "this browser callback with Atlassian. Retry Connect Jira."
            ) from None
        attempt = Challenge(
            client,
            secrets.token_urlsafe(48),
            secrets.token_urlsafe(32),
            time.monotonic() + 300,
            callback,
        )
        self.pending = attempt
        digest = hashlib.sha256(attempt.verifier.encode()).digest()
        return (
            AUTH
            + "/authorize?"
            + urlencode(
                {
                    "client_id": client,
                    "redirect_uri": callback,
                    "response_type": "code",
                    "scope": SCOPES,
                    "resource": RESOURCE,
                    "state": attempt.state,
                    "code_challenge_method": "S256",
                    "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
                }
            )
        )

    async def load(self) -> Grant | None:
        """No keyring, including on a headless host, leaves manual setup available."""
        try:
            raw = await asyncio.to_thread(keyring.get_password, self.service, "atlassian")
            return Grant.model_validate_json(raw) if raw is not None else None
        except KeyringError, ValueError:
            return None

    async def _save(self, grant: Grant) -> None:
        raw = json.dumps(
            {
                **grant.model_dump(exclude={"access", "refresh"}),
                "access": grant.access.get_secret_value(),
                "refresh": grant.refresh.get_secret_value(),
            }
        )
        try:
            await asyncio.to_thread(keyring.set_password, self.service, "atlassian", raw)
        except KeyringError:
            raise UnavailableError("Unlock the system keyring or use API token setup.") from None

    async def finish(self, state: str, code: SecretStr, *, preferred: str = "") -> None:
        """Consume state before contacting the issuer, then discover authorized sites."""
        async with self.lock:
            attempt = self.pending
            if (
                not attempt
                or not secrets.compare_digest(attempt.state.encode(), state.encode())
                or attempt.expires <= time.monotonic()
            ):
                raise BadRequestError(EXPIRED)
            self.pending = None
            try:
                grant = await _exchange(
                    attempt.client,
                    grant_type="authorization_code",
                    code=code.get_secret_value(),
                    redirect_uri=attempt.callback,
                    code_verifier=attempt.verifier,
                )
                grant.sites = await _discover(grant.access)
            except Exception:  # noqa: BLE001
                raise UnavailableError(FAILED) from None
            if self.site:
                grant.sites = [s for s in grant.sites if s == self.site]
            if not grant.sites:
                raise BadRequestError(
                    "No permitted Atlassian Cloud site was found for this account."
                )
            if preferred in grant.sites:
                grant.selected = preferred
            elif len(grant.sites) == 1:
                grant.selected = grant.sites[0]
            await self._save(grant)

    async def select(self, host: str) -> None:
        """Choose only a site returned by the authenticated provider."""
        async with self.lock:
            grant = await self.load()
            if not grant or host not in grant.sites or (self.site and self.site != host):
                raise BadRequestError("Select one of your permitted sites.")
            grant.selected = host
            await self._save(grant)

    async def access(self, host: str) -> SecretStr:
        """Refresh expiring grants without starting an interactive login from a tool."""
        async with self.lock:
            grant = await self.load()
            if not grant or not host or grant.selected != host or (self.site and self.site != host):
                raise UnavailableError("Reconnect Atlassian and choose a site.")
            if grant.expires < time.time() + 60:
                try:
                    renewed = await _exchange(
                        grant.client,
                        grant_type="refresh_token",
                        refresh_token=grant.refresh.get_secret_value(),
                    )
                except Exception:  # noqa: BLE001
                    raise UnavailableError(FAILED) from None
                renewed.selected = host
                renewed.sites = grant.sites
                await self._save(renewed)
                return renewed.access
            return grant.access

    async def disconnect(self) -> None:
        """Forget this local connection. Provider-side grants are managed by Atlassian."""
        async with self.lock:
            self.pending = None
            try:
                await asyncio.to_thread(keyring.delete_password, self.service, "atlassian")
            except PasswordDeleteError:
                if await self.load():
                    raise UnavailableError("Could not remove the saved connection.") from None
            except KeyringError:
                raise UnavailableError("Unlock the system keyring to disconnect.") from None

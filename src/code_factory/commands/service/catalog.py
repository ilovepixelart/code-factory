"""Read-only repository listings on fixed cloud API endpoints, never user-supplied hosts."""

import re
from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from code_factory.platform.errors import BadRequestError, UnavailableError
from code_factory.platform.text.git_auth import provider_headers
from code_factory.platform.text.git_host import GitHost, HostedRepository, hosted_repository
from code_factory.settings.service import Provider

PAGE_SIZE = 100
MAX_PAGES = 50
_GITHUB_OWN_REPOS = "https://api.github.com/user/repos"


def namespace_for(host: GitHost, value: str) -> str:
    """Validate the namespace of a cloud provider."""
    parts = value.strip().split("/")
    if host != GitHost.GITLAB and len(parts) != 1:
        raise BadRequestError("Enter the organization name, without a URL.")
    if not all(re.fullmatch(r"\w[\w.-]{0,99}", part, re.ASCII) for part in parts):
        raise BadRequestError("Enter a valid account or organization name.")
    return "/".join(parts)


def _endpoint(provider: Provider) -> str:
    owner = quote(provider.namespace, safe="")
    if provider.host == GitHost.GITHUB:
        return f"https://api.github.com/orgs/{owner}/repos"
    if provider.host == GitHost.GITLAB:
        return f"https://gitlab.com/api/v4/groups/{owner}/projects"
    return f"https://dev.azure.com/{owner}/_apis/git/repositories?api-version=7.1"


def _remote(provider: Provider, row: dict[str, Any]) -> HostedRepository:
    if provider.host == GitHost.AZURE:
        parts = (provider.namespace, row["project"]["name"], row["name"])
        url = HostedRepository(provider.host, parts).web
    else:
        url = row["html_url" if provider.host == GitHost.GITHUB else "web_url"]
    remote = hosted_repository(url)
    if (
        not remote
        or remote.host != provider.host
        or not "/".join(remote.parts).casefold().startswith(provider.namespace.casefold() + "/")
    ):
        raise ValueError
    return remote


def _page(provider: Provider, rows: object) -> list[HostedRepository]:
    if not isinstance(rows, list):
        raise TypeError
    return [_remote(provider, row) for row in rows]


async def _personal_endpoint(client: httpx.AsyncClient, provider: Provider) -> str:
    """Only the token owner's personal listing includes private repositories."""
    if "authorization" in client.headers:
        profile = await client.get("https://api.github.com/user")
        profile.raise_for_status()
        if profile.json()["login"].casefold() == provider.namespace.casefold():
            return _GITHUB_OWN_REPOS
    return f"https://api.github.com/users/{quote(provider.namespace, safe='')}/repos"


def _params(host: GitHost, endpoint: str, page: int) -> dict[str, int | str] | None:
    if host == GitHost.AZURE:
        return None
    params: dict[str, int | str] = {"per_page": PAGE_SIZE, "page": page}
    if host == GitHost.GITLAB:
        params.update(include_subgroups="true", with_shared="false")
    if endpoint == _GITHUB_OWN_REPOS:
        params["affiliation"] = "owner"
    return params


async def catalog(provider: Provider, key: SecretStr | None) -> list[HostedRepository]:
    """List canonical repositories without following redirects."""
    headers = provider_headers(provider.host, key.get_secret_value() if key is not None else "")
    endpoint = _endpoint(provider)
    found = set()
    try:
        async with httpx.AsyncClient(
            headers=headers, timeout=20, follow_redirects=False, trust_env=False
        ) as client:
            for page in range(1, MAX_PAGES + 1):
                response = await client.get(endpoint, params=_params(provider.host, endpoint, page))
                if (
                    response.status_code == HTTPStatus.NOT_FOUND
                    and provider.host == GitHost.GITHUB
                    and page == 1
                ):
                    endpoint = await _personal_endpoint(client, provider)
                    response = await client.get(
                        endpoint, params=_params(provider.host, endpoint, page)
                    )
                response.raise_for_status()
                rows = response.json()
                if provider.host == GitHost.AZURE:
                    rows = rows["value"]
                found.update(_page(provider, rows))
                if len(rows) < PAGE_SIZE or provider.host == GitHost.AZURE:
                    return sorted(found, key=lambda r: r.parts)
    except httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError:
        raise UnavailableError(
            "Could not list repositories. Check the provider, account and read access."
        ) from None
    raise UnavailableError("Too many repositories. Select a smaller group.")

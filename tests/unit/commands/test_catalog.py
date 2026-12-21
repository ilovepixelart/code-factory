"""GitHub account catalogs stay scoped to the selected namespace on every page."""

import httpx
import pytest
from pydantic import SecretStr

from code_factory.commands.service.catalog import PAGE_SIZE, catalog
from code_factory.platform.errors import UnavailableError
from code_factory.platform.text.git_host import GitHost
from code_factory.settings.service import Provider

ACCOUNT = Provider("id", GitHost.GITHUB, "Owner", "reference")
KEY = SecretStr("fixture-only-canary")


@pytest.mark.parametrize("login", ["owner", "someone-else"])
async def test_github_personal_catalog_preserves_namespace_and_paging(
    monkeypatch: pytest.MonkeyPatch, login: str
) -> None:
    paths: list[str] = []
    own = login == "owner"
    endpoint = "/user/repos" if own else "/users/Owner/repos"

    async def respond(_self: object, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.com"
        assert request.headers["authorization"] == "Bearer " + KEY.get_secret_value()
        assert KEY.get_secret_value() not in str(request.url)
        paths.append(request.url.path)
        if request.url.path == "/orgs/Owner/repos":
            return httpx.Response(404, request=request)
        if request.url.path == "/user":
            return httpx.Response(200, json={"login": login}, request=request)
        assert request.url.path == endpoint
        assert request.url.params.get("affiliation") == ("owner" if own else None)
        page = int(request.url.params["page"])
        assert page in {1, 2}
        rows = [{"html_url": f"https://github.com/Owner/repo-{page}"}]
        return httpx.Response(200, json=rows * (PAGE_SIZE if page == 1 else 1), request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    results = await catalog(ACCOUNT, KEY)
    assert [repo.parts for repo in results] == [("Owner", "repo-1"), ("Owner", "repo-2")]
    assert paths == ["/orgs/Owner/repos", "/user", endpoint, endpoint]


@pytest.mark.parametrize("failure", ["unauthorized", "wrong repository", "missing login"])
async def test_github_personal_catalog_fails_closed(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    async def respond(_self: object, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/orgs/Owner/repos":
            return httpx.Response(404, request=request)
        if request.url.path == "/user":
            if failure == "unauthorized":
                return httpx.Response(401, text=KEY.get_secret_value(), request=request)
            identity = {} if failure == "missing login" else {"login": "Owner"}
            return httpx.Response(200, json=identity, request=request)
        assert failure == "wrong repository"
        assert request.url.path == "/user/repos"
        rows = [{"html_url": "https://github.com/Other/not-ours"}]
        return httpx.Response(200, json=rows, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    with pytest.raises(UnavailableError) as error:
        await catalog(ACCOUNT, KEY)
    assert KEY.get_secret_value() not in str(error.value)


async def test_incomplete_catalog_is_not_offered_as_a_complete_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def respond(_self: object, request: httpx.Request) -> httpx.Response:
        rows = [{"html_url": "https://github.com/Owner/tool"}] * PAGE_SIZE
        return httpx.Response(200, json=rows, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    monkeypatch.setattr("code_factory.commands.service.catalog.MAX_PAGES", 1)
    with pytest.raises(UnavailableError, match="Too many repositories"):
        await catalog(ACCOUNT, KEY)

"""The Sessions routes over HTTP: the refusals each query parameter has."""

import httpx
import pytest

from code_factory.sessions.service import SessionService

PROBLEM = "application/problem+json"


async def test_an_unknown_sessions_timeline_and_call_are_404(client: httpx.AsyncClient) -> None:
    timeline = await client.get("/api/sessions/no-such-session/timeline")
    call = await client.get("/api/sessions/no-such-session/calls/1")

    assert (timeline.status_code, call.status_code) == (404, 404)
    assert timeline.headers["content-type"] == PROBLEM


@pytest.mark.parametrize(
    ("query", "detail"),
    [("page=0", "page must be a whole number from 1"),
     ("size=101", "size must be a whole number from 1 to 100")],
)  # fmt: skip
async def test_a_page_out_of_range_is_400_with_its_rule(
    client: httpx.AsyncClient, query: str, detail: str
) -> None:
    response = await client.get(f"/api/sessions?{query}")

    assert response.status_code == 400
    assert response.json()["detail"] == detail


@pytest.mark.parametrize(
    ("path", "pointer"),
    [("/api/sessions?state=sleeping", "/query/state"),
     ("/api/sessions/s1/timeline?last=0", "/query/last"),
     (f"/api/sessions/s1/timeline?last={2**31}", "/query/last"),
     (f"/api/sessions/s1/timeline?first_seq={2**63}", "/query/first_seq"),
     (f"/api/sessions/s1/calls/{2**63}", "/path/seq"),
     ("/api/sessions/s1/calls/first", "/path/seq")],
)  # fmt: skip
async def test_a_parameter_of_the_wrong_kind_is_400_pointing_at_it(
    client: httpx.AsyncClient, path: str, pointer: str
) -> None:
    response = await client.get(path)

    assert response.status_code == 400
    assert [e["pointer"] for e in response.json()["errors"]] == [pointer]


@pytest.mark.usefixtures("sample")
async def test_timeline_accepts_the_largest_database_window_and_anchor(
    client: httpx.AsyncClient, sessions: SessionService
) -> None:
    await sessions.ingest_once()
    response = await client.get(
        "/api/sessions/s-idle/timeline", params={"last": 2**31 - 1, "first_seq": 2**63 - 1}
    )
    assert response.status_code == 200
    assert len(response.json()["entries"]) == response.json()["total"] == 8


async def test_usage_of_no_known_session_is_empty(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/sessions/usage?session=nobody&session=none")

    assert (response.status_code, response.json()) == (200, {})

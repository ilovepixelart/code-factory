"""A tracker's HTTP answers as the adapter reads them: Jira page after page."""

import json

import httpx
import pytest
from pydantic import SecretStr

from code_factory.delivery.adapters.trackers import TrackerError, jira_page, linear_page
from code_factory.delivery.models import Tracker

SITE = "https://acme.atlassian.net"


def _issue(key: str) -> dict[str, object]:
    return {"key": key, "fields": {"summary": key}}


async def test_jira_is_read_page_after_page_until_its_last() -> None:
    asked: list[dict[str, str]] = []
    pages = {
        None: {"issues": [_issue("S-1")], "nextPageToken": "p2", "isLast": False},
        "p2": {"issues": [_issue("S-2")], "isLast": True},
    }

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        return httpx.Response(200, json=pages[request.url.params.get("nextPageToken")])

    tracker = Tracker(kind="jira", url=SITE, key=SecretStr("k"), jql="project = S", email="a@b")
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        first = await jira_page(client, tracker, "")
        second = await jira_page(client, tracker, first.following)
        assert second.following == ""
        items = first.items + second.items

    assert [i.url for i in items] == [f"{SITE}/browse/S-1", f"{SITE}/browse/S-2"]
    assert [(a["jql"], a.get("nextPageToken")) for a in asked] == [
        ("project = S", None),
        ("project = S", "p2"),
    ]
    assert "issuelinks" in asked[0]["fields"]


@pytest.mark.parametrize("body", [b"<html>gateway error</html>", b"\xff"])
async def test_unreadable_jira_page_is_a_recoverable_tracker_failure(body: bytes) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if "nextPageToken" in request.url.params:
            return httpx.Response(200, content=body)
        return httpx.Response(200, json={"issues": [_issue("S-1")], "nextPageToken": "p2"})

    tracker = Tracker(kind="jira", url=SITE, key=SecretStr("k"), jql="project = S", email="a@b")
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(TrackerError, match="jira returned unreadable JSON"):
            await jira_page(client, tracker, "p2")


async def test_linear_rejects_partial_data_with_graphql_errors() -> None:
    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"data": {"issues": {"nodes": []}}, "errors": [{"message": "forbidden"}]}
        )

    tracker = Tracker(kind="linear", url="https://api.linear.app/graphql", key=SecretStr("k"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(TrackerError, match="GraphQL error"):
            await linear_page(client, tracker, "")


async def test_linear_reads_the_101st_issue_using_the_returned_cursor() -> None:
    cursors = []

    def answer(request: httpx.Request) -> httpx.Response:
        cursor = json.loads(request.content)["variables"]["after"]
        cursors.append(cursor)
        numbers = range(100) if cursor is None else [100]
        nodes = [
            {
                "id": str(i),
                "url": f"https://linear.app/example/issue/{i}",
                "inverseRelations": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            }
            for i in numbers
        ]
        info = {"hasNextPage": cursor is None, "endCursor": "opaque-token"}
        return httpx.Response(
            200,
            json={
                "data": {
                    "organization": {"id": "org"},
                    "issues": {"nodes": nodes, "pageInfo": info},
                }
            },
        )

    tracker = Tracker(kind="linear", url="https://api.linear.app/graphql", key=SecretStr("k"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        first = await linear_page(client, tracker, "")
        last = await linear_page(client, tracker, first.following)
    assert cursors == [None, "opaque-token"]
    assert [i.external_id for i in first.items + last.items] == [str(i) for i in range(101)]
    assert last.following == ""


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({"data": {}}, "issues page"),
        ({"data": {"issues": {"nodes": []}}}, "page information"),
        (
            {
                "data": {
                    "issues": {"nodes": [], "pageInfo": {"hasNextPage": True, "endCursor": "prev"}}
                }
            },
            "continuation cursor",
        ),
    ],
)
async def test_linear_rejects_incomplete_or_repeated_pages(answer: object, reason: str) -> None:
    tracker = Tracker(kind="linear", url="https://api.linear.app/graphql", key=SecretStr("k"))
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(TrackerError, match=reason):
            await linear_page(client, tracker, "prev")


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({}, "issues page"),
        ({"issues": [], "nextPageToken": "prev"}, "continuation token"),
        ({"issues": [], "isLast": False}, "page information"),
    ],
)
async def test_jira_rejects_incomplete_or_repeated_pages(answer: object, reason: str) -> None:
    tracker = Tracker(kind="jira", url=SITE, key=SecretStr("k"))
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(TrackerError, match=reason):
            await jira_page(client, tracker, "prev")


async def test_linear_retries_page_and_finds_blocker_on_second_relation_page() -> None:
    interrupted = False

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal interrupted
        variables = json.loads(request.content)["variables"]
        if variables == {"after": None}:
            relations = {"nodes": [], "pageInfo": {"hasNextPage": True, "endCursor": "rel2"}}
            node = {"id": "child", "url": "child-url", "inverseRelations": relations}
            data = {
                "organization": {"id": "org"},
                "issues": {"nodes": [node], "pageInfo": {"hasNextPage": False}},
            }
        else:
            assert variables == {"id": "child", "after": "rel2"}
            if not interrupted:
                interrupted = True
                return httpx.Response(200, json={"errors": [{"message": "interrupted"}]})
            blocker = {"type": "blocks", "issue": {"id": "parent", "url": "parent-url"}}
            data = {
                "issue": {
                    "inverseRelations": {"nodes": [blocker], "pageInfo": {"hasNextPage": False}}
                }
            }
        return httpx.Response(200, json={"data": data})

    tracker = Tracker(kind="linear", url="https://api.linear.app/graphql", key=SecretStr("k"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(TrackerError, match="relation query error"):
            await linear_page(client, tracker, "")
        page = await linear_page(client, tracker, "")
    assert page.items[0].blocked_by == ["parent-url"]
    assert page.items[0].reference_ids == {"parent-url": "parent"}


async def test_linear_stops_when_relation_pages_cycle() -> None:
    cursors: list[str | None] = []

    def answer(request: httpx.Request) -> httpx.Response:
        cursor = json.loads(request.content)["variables"]["after"]
        cursors.append(cursor)
        assert len(cursors) <= 3
        relations = {
            "nodes": [],
            "pageInfo": {"hasNextPage": True, "endCursor": "b" if cursor == "a" else "a"},
        }
        issue = {"id": "child", "url": "child-url", "inverseRelations": relations}
        data = (
            {"issue": issue}
            if cursor
            else {
                "organization": {"id": "org"},
                "issues": {"nodes": [issue], "pageInfo": {"hasNextPage": False}},
            }
        )
        return httpx.Response(200, json={"data": data})

    tracker = Tracker(kind="linear", url="https://api.linear.app/graphql", key=SecretStr("k"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(TrackerError, match="repeated a relation cursor"):
            await linear_page(client, tracker, "")
    assert cursors == [None, "a", "b"]

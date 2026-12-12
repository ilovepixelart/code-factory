"""The trackers' HTTP APIs: one read of each, its answer handed back as JSON."""

from dataclasses import dataclass
from typing import Any

import httpx

from code_factory.delivery.models import Tracker, TrackerItem
from code_factory.delivery.rules.trackers import (
    JIRA_FIELDS,
    jira_items,
    linear_items,
    linear_query,
    slack_item,
    slack_messages,
)
from code_factory.platform.errors import CodeFactoryError

TIMEOUT_S = 20.0


class TrackerError(CodeFactoryError):
    """A tracker refused or did not answer; the message names which and why."""


def _answer(kind: str, response: httpx.Response) -> object:
    if response.status_code != httpx.codes.OK:
        msg = f"{kind} answered {response.status_code}: check the key and its address in [intake]"
        raise TrackerError(msg)
    try:
        answer = response.json()
    except ValueError as error:
        msg = f"{kind} returned unreadable JSON"
        raise TrackerError(msg) from error
    if kind == "slack" and not (isinstance(answer, dict) and answer.get("ok")):
        error = answer.get("error") if isinstance(answer, dict) else "no answer"
        raise TrackerError(f"slack refused: {error}")
    return answer


@dataclass(frozen=True)
class TrackerPage:
    """One issue page and the opaque cursor for its successor."""

    items: list[TrackerItem]
    following: str


async def linear_page(client: httpx.AsyncClient, tracker: Tracker, cursor: str) -> TrackerPage:
    """Read one Linear issues connection page."""
    response = await client.post(
        tracker.url,
        json={
            "query": linear_query(tracker.label, assigned=tracker.assigned),
            "variables": {"after": cursor or None},
        },
        headers={"Authorization": tracker.key.get_secret_value()},
    )
    answer = _answer("linear", response)
    if isinstance(answer, dict) and answer.get("errors"):
        raise TrackerError("linear reported a GraphQL error")
    data = answer.get("data") if isinstance(answer, dict) else None
    issues = data.get("issues") if isinstance(data, dict) else None
    if not isinstance(issues, dict) or not isinstance(issues.get("nodes"), list):
        raise TrackerError("linear returned an invalid issues page")
    following = _linear_cursor(issues.get("pageInfo"), cursor)
    for node in issues["nodes"]:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            raise TrackerError("linear returned an invalid issue")
        await _complete_relations(client, tracker, node)
    return TrackerPage(linear_items(answer), following)


def _linear_cursor(info: object, cursor: str) -> str:
    if not isinstance(info, dict) or not isinstance(info.get("hasNextPage"), bool):
        raise TrackerError("linear returned invalid page information")
    following = info.get("endCursor") if info["hasNextPage"] else ""
    if not isinstance(following, str) or (info["hasNextPage"] and following in ("", cursor)):
        raise TrackerError("linear returned an invalid continuation cursor")
    return following


_RELATIONS = """query IntakeRelations($id: String!, $after: String!) {
  issue(id: $id) { inverseRelations(after: $after) {
    pageInfo { hasNextPage endCursor } nodes { type issue { id url } }
  } }
}"""


def _relation_page(response: httpx.Response) -> dict[str, Any]:
    answer = _answer("linear", response)
    if not isinstance(answer, dict) or answer.get("errors"):
        raise TrackerError("linear reported a relation query error")
    data = answer.get("data")
    issue = data.get("issue") if isinstance(data, dict) else None
    connection = issue.get("inverseRelations") if isinstance(issue, dict) else None
    if not isinstance(connection, dict) or not isinstance(connection.get("nodes"), list):
        raise TrackerError("linear returned invalid issue relations")
    return connection


async def _complete_relations(
    client: httpx.AsyncClient, tracker: Tracker, node: dict[str, Any]
) -> None:
    connection = node.get("inverseRelations")
    if not isinstance(connection, dict) or not isinstance(connection.get("nodes"), list):
        raise TrackerError("linear returned invalid issue relations")
    nodes = connection["nodes"]
    cursor = _linear_cursor(connection.get("pageInfo"), "")
    seen: set[str] = set()
    while cursor:
        if cursor in seen:
            raise TrackerError("linear repeated a relation cursor")
        seen.add(cursor)
        response = await client.post(
            tracker.url,
            json={"query": _RELATIONS, "variables": {"id": node["id"], "after": cursor}},
            headers={"Authorization": tracker.key.get_secret_value()},
        )
        connection = _relation_page(response)
        # Keep only incoming blockers across continuation pages. Other relation types
        # do not contribute to intake and can be discarded with the HTTP response.
        nodes.extend(
            relation
            for relation in connection["nodes"]
            if isinstance(relation, dict) and relation.get("type") == "blocks"
        )
        cursor = _linear_cursor(connection.get("pageInfo"), cursor)


async def jira_page(client: httpx.AsyncClient, tracker: Tracker, cursor: str) -> TrackerPage:
    """Read one Jira enhanced JQL search page."""
    params: dict[str, str | int] = {"jql": tracker.jql, "fields": JIRA_FIELDS, "maxResults": 100}
    if cursor:
        params["nextPageToken"] = cursor
    response = await client.get(
        f"{tracker.url.rstrip('/')}/rest/api/3/search/jql",
        params=params,
        auth=(tracker.email, tracker.key.get_secret_value()),
    )
    answer = _answer("jira", response)
    if not isinstance(answer, dict) or not isinstance(answer.get("issues"), list):
        raise TrackerError("jira returned an invalid issues page")
    following = answer.get("nextPageToken", "")
    if not isinstance(following, str) or (following and following == cursor):
        raise TrackerError("jira returned an invalid continuation token")
    if answer.get("isLast", not following) is not (not following):
        raise TrackerError("jira returned inconsistent page information")
    return TrackerPage(jira_items(answer, tracker.url), following)


async def read_slack(client: httpx.AsyncClient, tracker: Tracker) -> list[TrackerItem]:
    """Messages of the channel carrying the reaction, each linked by its permalink."""
    api = tracker.url.rstrip("/")
    headers = {"Authorization": f"Bearer {tracker.key.get_secret_value()}"}
    history = await client.get(
        f"{api}/conversations.history",
        params={"channel": tracker.channel, "limit": 100},
        headers=headers,
    )
    items = []
    for ts, text in slack_messages(_answer("slack", history), tracker.reaction):
        link = await client.get(
            f"{api}/chat.getPermalink",
            params={"channel": tracker.channel, "message_ts": ts},
            headers=headers,
        )
        permalink = _answer("slack", link)
        url = permalink.get("permalink") if isinstance(permalink, dict) else None
        if isinstance(url, str) and url:
            items.append(slack_item(url, text))
    return items


_READERS = {"linear": linear_page, "jira": jira_page}


async def read_tracker(tracker: Tracker, cursor: str) -> TrackerPage:
    """The items `tracker` holds for the board; `TrackerError` when it cannot be read."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            if tracker.kind == "slack":
                return TrackerPage(await read_slack(client, tracker), "")
            return await _READERS[tracker.kind](client, tracker, cursor)
    except httpx.HTTPError as error:
        raise TrackerError(f"{tracker.kind} could not be reached: {error}") from error

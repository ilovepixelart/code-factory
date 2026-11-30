"""Read one bounded page of open GitHub issues from the tracked checkout."""

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from code_factory.delivery.adapters.gh import GhResult, GhRunner
from code_factory.platform.errors import UnavailableError

logger = logging.getLogger(__name__)

_QUERY = """
query IntakeIssues($owner:String!, $name:String!, $cursor:String, $labels:[String!], $size:Int!) {
  repository(owner:$owner, name:$name) {
    issues(first:$size, after:$cursor, states:OPEN, labels:$labels,
           orderBy:{field:CREATED_AT,direction:ASC}) {
      nodes { url title body author { login } labels(first:100) { nodes { name } } }
      pageInfo { hasNextPage endCursor }
    }
  }
}"""


class _Author(BaseModel):
    login: str


class _Label(BaseModel):
    name: str


class _Labels(BaseModel):
    nodes: list[_Label]


class Issue(BaseModel):
    """Fields needed to authorize and import one external issue."""

    url: str
    title: str
    body: str
    author: _Author | None
    labels: _Labels


class _PageInfo(BaseModel):
    has_next_page: bool = Field(alias="hasNextPage", strict=True)
    end_cursor: str | None = Field(alias="endCursor")


class _Connection(BaseModel):
    nodes: list[Issue]
    page_info: _PageInfo = Field(alias="pageInfo")


@dataclass(frozen=True)
class IssuePage:
    """Issues and the cursor to store after the page is processed."""

    issues: list[Issue]
    following: str


async def issue_page(gh: GhRunner, root: Path, cursor: str, label: str) -> IssuePage:
    """Read up to 100 issues, reducing the request size if the bounded CLI output fills."""
    argv = ["api", "graphql", "-F", "owner={owner}", "-F", "name={repo}", "-f", f"query={_QUERY}"]
    if cursor:
        argv += ["-f", f"cursor={cursor}"]
    if label:
        argv += ["-f", f"labels[]={label}"]
    size = 100
    while True:
        answer = await gh.run(root, [*argv, "-F", f"size={size}"])
        if not answer.truncated or size == 1:
            break
        size //= 2
    return _decode_page(answer, cursor, root)


def _decode_page(answer: GhResult, cursor: str, root: Path) -> IssuePage:
    try:
        payload = json.loads(answer.stdout)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        msg = "GitHub did not return an issue page"
        raise UnavailableError(msg)
    errors = payload.get("errors")
    if (
        cursor
        and isinstance(errors, list)
        and errors
        and all(isinstance(e, dict) and e.get("type") == "INVALID_CURSOR_ARGUMENTS" for e in errors)
    ):
        logger.warning("GitHub rejected the issue cursor for %s; restarting the sweep", root)
        return IssuePage([], "")
    if not answer.ok or errors:
        msg = "GitHub issue listing failed; the page will be retried"
        raise UnavailableError(msg)
    try:
        page = _Connection.model_validate(payload["data"]["repository"]["issues"])
    except (KeyError, TypeError, ValueError) as error:
        msg = "GitHub returned an incomplete issue page"
        raise UnavailableError(msg) from error
    following = page.page_info.end_cursor if page.page_info.has_next_page else ""
    if following is None or (page.page_info.has_next_page and following in {"", cursor}):
        msg = "GitHub returned an issue page without a usable next cursor"
        raise UnavailableError(msg)
    return IssuePage(page.nodes, following)

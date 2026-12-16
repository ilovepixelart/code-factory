"""Deleting a ticket, column limits, checks, merge and flow over HTTP."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.delivery.repository import DeliveryRepository
from code_factory.repositories.service import RepositoryService
from code_factory.tickets.models import NewTicket
from code_factory.tickets.service import TicketService


async def _tracked_ticket(
    app: FastAPI, tmp_path: Path, title: str = "Delete me"
) -> tuple[str, str]:
    services = app.state.services
    root = tmp_path / "writes-repo"
    root.mkdir(exist_ok=True)
    record = await services.get(RepositoryService).track(root)
    ticket = await services.get(TicketService).create(
        NewTicket(repository=record.name, title=title), by="owner"
    )
    return str(record.name), str(ticket.id)


async def test_a_deleted_ticket_is_gone_and_its_answer_carries_an_undo(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    repository, ticket = await _tracked_ticket(app, tmp_path)

    deleted = await client.delete(f"/api/tickets/{repository}/{ticket}")
    page = await client.get(f"/api/tickets/{repository}/{ticket}")

    assert deleted.status_code == 200
    assert deleted.json()["undo"]
    assert page.status_code == 404


async def test_a_column_limit_is_set_cleared_and_refused_for_an_unknown_stage(
    client: httpx.AsyncClient,
) -> None:
    put = await client.put("/api/columns/build/limit", json={"limit": 3})
    cleared = await client.put("/api/columns/build/limit", json={"limit": None})
    odd = await client.put("/api/columns/deploy/limit", json={"limit": 3})

    assert (put.status_code, cleared.status_code) == (200, 200)
    assert (odd.status_code, odd.json()["detail"]) == (400, "unknown stage deploy")


async def test_checks_and_merge_of_an_unknown_ticket_are_404(client: httpx.AsyncClient) -> None:
    checks = await client.post("/api/tickets/sample/CF-999999/checks")
    merge = await client.post("/api/tickets/sample/CF-999999/merge")

    assert (checks.status_code, merge.status_code) == (404, 404)


async def test_a_ticket_with_no_pull_request_does_not_merge(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    repository, ticket = await _tracked_ticket(app, tmp_path, "Nothing shipped")

    response = await client.post(f"/api/tickets/{repository}/{ticket}/merge")

    assert (response.status_code, response.json()["detail"]) == (
        409,
        "its pull request is not open and green",
    )


async def test_flow_refuses_an_unknown_range(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/flow?range=1y")
    week = await client.get("/api/flow")

    assert response.status_code == 400
    assert [e["pointer"] for e in response.json()["errors"]] == ["/query/range"]
    assert (week.status_code, week.json()["range"]) == (200, "7d")


async def test_recreate_trashed_jira_ticket(
    db_session: AsyncSession, client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    repo, _ = await _tracked_ticket(app, tmp_path)
    url = "https://example.atlassian.net/browse/SI-965"
    body = {"repository": repo, "title": "Original", "source": url}
    first = await client.post("/api/tickets", json=body)
    assert first.status_code == 201, first.text
    old = first.json()["id"]
    delivery = DeliveryRepository(db_session)
    await delivery.record_intake(repo, url, "jira", old, datetime.now(UTC))
    duplicate = await client.post("/api/tickets", json={**body, "source": "SI-965"})
    assert duplicate.status_code == 409
    assert old in duplicate.text
    deleted = await client.delete(f"/api/tickets/{repo}/{old}")
    assert deleted.status_code == 200
    conflict = await client.post("/api/tickets", json=body)
    assert conflict.status_code == 409
    assert "in Trash" in conflict.text
    fresh = {**body, "title": "Fresh", "source_action": "replace", "source_ticket": old}
    assert (
        await client.post("/api/tickets", json={**fresh, "source_ticket": "CF-999999"})
    ).status_code == 409
    new = await client.post("/api/tickets", json=fresh)
    assert new.status_code == 201, new.text
    replacement = new.json()["id"]
    assert replacement != old
    assert (await delivery.imported_tickets(repo))[url] == replacement
    tickets = app.state.services.get(TicketService)
    assert await tickets.intake_source_id(repo, url) == replacement
    assert (await client.post("/api/tickets", json=fresh)).status_code == 409
    assert (await client.post(f"/api/undo/{deleted.json()['undo']}")).status_code == 200
    assert (await tickets.get(old)).source == ""
    assert (await tickets.get(replacement)).source == url


async def test_restore_trashed_jira_ticket(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    repo, _ = await _tracked_ticket(app, tmp_path)
    body = {"repository": repo, "title": "Original", "source": "SI-965"}
    old = (await client.post("/api/tickets", json=body)).json()["id"]
    await client.delete(f"/api/tickets/{repo}/{old}")
    restore = {**body, "title": "Ignored", "source_action": "restore", "source_ticket": old}
    response = await client.post("/api/tickets", json=restore)
    assert response.status_code == 200
    assert response.json()["id"] == old
    assert (await app.state.services.get(TicketService).get(old)).title == "Original"


async def test_archived_jira_issue_can_be_replaced_once(
    client: httpx.AsyncClient, app: FastAPI, tmp_path: Path
) -> None:
    repo, _ = await _tracked_ticket(app, tmp_path)
    source = "https://example.atlassian.net/browse/SI-965"
    body = {"repository": repo, "source": source, "title": "Original"}
    old = (await client.post("/api/tickets", json=body)).json()["id"]
    path = f"/api/tickets/{repo}/{old}"
    assert (await client.patch(path, json={"archived": "true"})).status_code == 200
    conflict = await client.post("/api/tickets", json=body)
    assert conflict.status_code == 409
    assert "is archived." in conflict.text
    fresh = {**body, "source_action": "replace", "source_ticket": old, "title": "New"}
    response = await client.post("/api/tickets", json=fresh)
    assert response.status_code == 201, response.text
    tickets = app.state.services.get(TicketService)
    original = await tickets.get(old)
    assert original.archived
    assert not original.source
    assert (await tickets.get(response.json()["id"])).source == source
    assert (await client.post("/api/tickets", json=fresh)).status_code == 409

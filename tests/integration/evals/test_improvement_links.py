"""Provider-neutral improvement links through both public HTTP endpoints."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from code_factory.delivery.models import PullReading, PullState
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.tables import PullHistoryRow
from code_factory.evals.service.improvements import LinkedImprovements
from code_factory.evals.tables import ImprovementLinkRow, JudgementRow
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork, create_engine, create_session_factory
from code_factory.tickets.tables import TicketRow

PULLS = (
    "https://github.com/acme/repo/pull/17",
    "https://gitlab.com/acme/repo/-/merge_requests/17",
    "https://dev.azure.com/acme/project/_git/repo/pullrequest/17",
)


@pytest.mark.parametrize("url", PULLS)
async def test_linked_pr_lifecycle(url: str, client: httpx.AsyncClient, uow: UnitOfWork) -> None:
    now = datetime.now(UTC)
    async with uow() as session:
        ticket = TicketRow(repository="sample", title="Repair failing scorer")
        session.add(ticket)
        await session.flush()
        ticket_id = f"CF-{ticket.number}"
        await DeliveryRepository(session).record_pull(
            ticket_id, "sample", url, PullReading(title="Host PR title", state="open"), now
        )
        evidence = [
            JudgementRow(
                repository=repository,
                session_id="session",
                kind="answer",
                at=now,
                scorer="review",
                answer=answer,
                started_by="owner",
            )
            for repository, answer in (
                ("sample", "no"),
                ("sample", "no"),
                ("other", "no"),
                ("sample", "yes"),
            )
        ]
        session.add_all(evidence)
        await session.flush()
        first, second, other, passing = [entry.id for entry in evidence]
    endpoint = "/api/evals/improvement-links"
    body = {"repository": "sample", "pull_url": url}
    for failure in (first, first, second):
        response = await client.put(endpoint, json=body | {"failure_id": failure})
        assert response.status_code == 204, response.text
    for failure in (other, passing):
        response = await client.put(endpoint, json=body | {"failure_id": failure})
        assert response.status_code == 400
    endpoint = "/api/evals/improvement-failures"
    response = await client.get(endpoint, params={"pull_url": url})
    assert response.status_code == 200
    assert len(response.json()) == 2
    for row in response.json():
        assert row["scorer"] == "review"
        assert row["session_id"] == "session"
        assert row["repository"] == "sample"
    missing = await client.get(endpoint, params={"pull_url": url + "-unknown"})
    assert missing.json() == []
    states: tuple[PullState, ...] = ("open", "closed", "open", "merged")
    for state in states:
        async with uow() as session:
            await DeliveryRepository(session).record_pull(
                ticket_id, "sample", url, PullReading(state=state), now
            )
        response = await client.get("/api/factory/improvements")
        assert response.status_code == 200
        [item] = response.json()["items"]
        assert item["url"] == url
        assert item["number"] == 17
        assert item["failures"] == 2
        assert item["state"] == state
        assert item["title"] == "Host PR title"


async def test_failure_details_mask_and_bound_the_newest_evidence(
    client: httpx.AsyncClient, uow: UnitOfWork
) -> None:
    now = datetime.now(UTC)
    url = PULLS[0]
    async with uow() as session:
        ticket = TicketRow(repository="sample", title="Repair")
        session.add(ticket)
        await session.flush()
        await DeliveryRepository(session).record_pull(
            f"CF-{ticket.number}", "sample", url, PullReading(state="open"), now
        )
        rows = [
            JudgementRow(
                repository="sample",
                session_id=f"s-{n}",
                kind="answer",
                at=now - timedelta(seconds=n),
                scorer="review",
                answer="no",
                started_by="owner",
                evidence="token=fixture-value " + "x" * 400,
                log="private judge log",
            )
            for n in range(51)
        ]
        session.add_all(rows)
        await session.flush()
        session.add_all(ImprovementLinkRow(failure_id=row.id, pull_url=url) for row in rows)

    response = await client.get("/api/evals/improvement-failures", params={"pull_url": url})
    assert response.status_code == 200
    assert "fixture-value" not in response.text
    assert "private judge log" not in response.text
    details = response.json()
    assert [item["session_id"] for item in details] == [f"s-{n}" for n in range(50)]
    assert details[0]["evidence"].startswith("token=[redacted] ")
    assert len(details[0]["evidence"]) == 300


async def test_replaced_pr_and_reused_number_keep_their_own_evidence(
    client: httpx.AsyncClient, uow: UnitOfWork
) -> None:
    now = datetime.now(UTC)
    links = []
    async with uow() as session:
        for repository, urls in (
            ("first", [PULLS[0], PULLS[0][:-2] + "18"]),
            ("second", [PULLS[1]]),
        ):
            ticket = TicketRow(repository=repository, title=repository)
            evidence = JudgementRow(
                repository=repository,
                session_id="s",
                kind="answer",
                at=now,
                scorer="review",
                answer="no",
                started_by="owner",
            )
            session.add_all([ticket, evidence])
            await session.flush()
            for url in urls:
                session.add(
                    PullHistoryRow(
                        url=url,
                        repository=repository,
                        ticket_number=ticket.number,
                        state="open",
                        opened_at=now,
                    )
                )
                links.append({"repository": repository, "failure_id": evidence.id, "pull_url": url})
    for link in links:
        response = await client.put("/api/evals/improvement-links", json=link)
        assert response.status_code == 204
    wrong = links[0] | {"pull_url": PULLS[1]}
    response = await client.put("/api/evals/improvement-links", json=wrong)
    assert response.status_code == 400
    response = await client.get("/api/factory/improvements")
    items = response.json()["items"]
    assert {row["url"] for row in items} == {link["pull_url"] for link in links}
    assert sorted(row["number"] for row in items) == [17, 17, 18]
    assert all(row["failures"] == 1 for row in items)


async def test_concurrent_improvement_links_count_one_failure(
    settings: Settings, serve_env: dict[str, str]
) -> None:
    engine = create_engine(
        settings.model_copy(update={"db_schema": serve_env["CODE_FACTORY_DB_SCHEMA"]})
    )
    uow = UnitOfWork(create_session_factory(engine))
    now = datetime.now(UTC)
    try:
        async with uow() as session:
            ticket = TicketRow(repository="sample", title="Repair")
            evidence = JudgementRow(
                repository="sample",
                session_id="s",
                kind="answer",
                at=now,
                scorer="review",
                answer="no",
                started_by="owner",
            )
            session.add_all([ticket, evidence])
            await session.flush()
            session.add(
                PullHistoryRow(
                    url=PULLS[0],
                    ticket_number=ticket.number,
                    repository="sample",
                    opened_at=now,
                    state="open",
                )
            )
            failure_id = evidence.id
        service = LinkedImprovements(uow)
        await asyncio.gather(*(service.link("sample", failure_id, PULLS[0]) for _ in range(4)))
        [item] = (await service.newest(3)).items
        assert item.failures == 1
    finally:
        await engine.dispose()

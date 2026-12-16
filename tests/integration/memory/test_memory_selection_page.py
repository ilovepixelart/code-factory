"""Memory HTTP reads follow the same expiration and selection rules as recall."""

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def test_page_distinguishes_selected_omitted_and_expired_lessons(
    client: httpx.AsyncClient, connection: AsyncConnection
) -> None:
    names = []
    for title in ("Read the ledger", "Inspect CI", "Remove temporary workaround"):
        body = {"repository": "sample", "kind": "lesson", "statement": title, "source": "CF-1"}
        if len(names) == 2:
            body["expires"] = "2020-01-01"
        response = await client.post("/api/memory", json=body)
        assert response.status_code == 201
        names.append(response.json()["id"])
    await connection.execute(
        text("""insert into runs (id,ticket_key,repository,stage,started_at,exit_code)
            values ('selection-run','CF-1','sample','build',now(),0)""")
    )
    await connection.execute(
        text("""insert into memory_deliveries (run_id,repository,entry_id,ticket_id,left_out)
            values ('selection-run','sample',:selected,'CF-1',false),
                   ('selection-run','sample',:omitted,'CF-1',true)"""),
        {"selected": names[0], "omitted": names[1]},
    )
    page = (await client.get("/api/memory?repository=sample")).json()
    records = {row["id"]: row for row in page["unreviewed"]}
    assert records[names[0]]["received_by"] == [{"run": "selection-run", "ticket_id": "CF-1"}]
    assert records[names[1]]["received_count"] == 0
    assert names[2] not in records
    assert page["retired"][0]["retired"] == "expired 2020-01-01"
    single = await client.get(f"/api/memory/sample/{names[0]}")
    assert single.json() == records[names[0]]


async def test_owner_sets_and_clears_an_expiry_without_retiring_the_entry(
    client: httpx.AsyncClient,
) -> None:
    created = await client.post(
        "/api/memory",
        json={"repository": "sample", "kind": "lesson", "statement": "Use UTC", "source": "CF-2"},
    )
    url = created.headers["location"]
    assert (await client.patch(url, json={"expires": "not-a-date"})).status_code == 400
    assert (await client.patch(url, json={"expires": "2099-12-31"})).status_code == 200
    assert (await client.get(url)).json()["expires"] == "2099-12-31"
    assert (await client.patch(url, json={"expires": "2020-01-01"})).status_code == 200
    assert (await client.get(url)).json()["retired"] == "expired 2020-01-01"
    assert (await client.patch(url, json={"expires": ""})).status_code == 200
    assert (await client.get(url)).json()["loaded"]

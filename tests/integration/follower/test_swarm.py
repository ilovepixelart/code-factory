"""Shared installation health uses the database clock and real service wiring."""

from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.follower.service.swarm import SwarmService, mark_drift
from code_factory.platform.db.capacity import ConnectionCapacity
from code_factory.repositories.service import RepositoryService
from git_support import make_repo


async def test_swarm_reports_local_checkout_and_expires(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path, connection: AsyncConnection
) -> None:
    services = app.state.services
    repo = make_repo(tmp_path, "trial")
    await services.get(RepositoryService).track(repo)
    swarm = services.get(SwarmService)
    await swarm.publish()
    response = await client.get("/api/swarm")
    assert response.status_code == 200
    report = response.json()
    assert report["connection_limit"] > 0
    (machine,) = report["machines"]
    assert machine["online"]
    assert machine["repositories"][0]["name"] == "trial"
    assert str(tmp_path) not in response.text
    assert "trial" in await swarm.blockers()
    await connection.execute(text("update factory_presence set beat_at=now()-interval '3 minutes'"))
    assert not (await swarm.dashboard()).machines[0].online
    assert not await swarm.blockers()


async def test_only_online_peers_can_block_automatic_checks(app: FastAPI, tmp_path: Path) -> None:
    services = app.state.services
    root = make_repo(tmp_path, "trial")
    await services.get(RepositoryService).track(root)
    swarm = services.get(SwarmService)
    await swarm.publish()
    (local,) = (await swarm.dashboard()).machines
    peer = local.model_copy(deep=True, update={"name": "peer", "version": "legacy"})
    peer.repositories[0].revision = "changed"
    peer.repositories[0].lockfile = "changed"
    original = local.model_copy(deep=True)
    mark_drift([local, peer])
    reasons = local.repositories[0].blockers
    assert "Incompatible Factory version on a peer" in reasons
    assert "Repository settings differ between machines" in reasons
    assert "Dependency locks differ for the same commit" in reasons
    peer.online = False
    mark_drift([original, peer])
    assert not original.repositories[0].blockers
    assert await swarm.check_ready("trial")
    (root / "pnpm-lock.yaml").write_text("changed")
    assert not await swarm.check_ready("trial")


async def test_dispatch_tracks_capacity_and_recovers_without_restarting(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    await services.get(RepositoryService).track(make_repo(tmp_path, "trial"))
    swarm = services.get(SwarmService)
    await swarm.publish()
    (machine,) = (await swarm.dashboard()).machines
    limit = machine.connection_limit
    capacity = ConnectionCapacity(maximum=limit + 3, reserved=3, clients=0, unknown=0)

    async def read(_session: object) -> ConnectionCapacity:
        return capacity

    monkeypatch.setattr("code_factory.follower.service.swarm.read_capacity", read)
    assert not await swarm.check_ready("trial")
    assert "budget" in (await swarm.dashboard()).machines[0].repositories[0].blockers[0]
    capacity = ConnectionCapacity(maximum=limit + 10, reserved=3, clients=limit + 6, unknown=0)
    assert not await swarm.check_ready("trial")
    capacity = ConnectionCapacity(maximum=limit + 10, reserved=3, clients=limit, unknown=0)
    assert await swarm.check_ready("trial")

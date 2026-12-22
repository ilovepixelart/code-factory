"""Shared installation health uses the database clock and real service wiring."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from code_factory.checks.models import EnvironmentReport
from code_factory.checks.service import CheckService
from code_factory.follower.service.swarm import SwarmService, mark_drift
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork
from code_factory.platform.db.capacity import ConnectionCapacity
from code_factory.repositories.service import RepositoryService
from code_factory.runs.service import RunService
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


async def test_swarm_attributes_cost_and_environment_to_the_owner(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    root = make_repo(tmp_path, "trial")
    config = root / ".code-factory" / "config.toml"
    config.parent.mkdir(exist_ok=True)
    config.write_text("[agents]\nslots=3\nsandbox=false\nmonthly_budget_usd=40\n")
    await services.get(RepositoryService).track(root)
    swarm = services.get(SwarmService)
    checks = services.get(CheckService)
    tools = EnvironmentReport(found=("git",), missing=(), advice=())
    probe = AsyncMock(return_value=("abc", tools, "rev"))
    monkeypatch.setattr(checks, "readiness", probe)
    result = SimpleNamespace(
        repository="trial", commit="abc", factory_id="", config_revision="rev", failed=False
    )
    monkeypatch.setattr(checks, "main_records", AsyncMock(return_value=[result]))
    run = SimpleNamespace(
        factory_id="",
        repository="trial",
        ticket_key="CF-2",
        stage="build",
        agent="writer",
        cost=1.5,
    )
    active = [SimpleNamespace(run=run), SimpleNamespace(run=SimpleNamespace(factory_id="peer"))]
    monkeypatch.setattr(services.get(RunService), "active_runs", AsyncMock(return_value=active))
    await swarm.publish()
    (machine,) = (await swarm.dashboard()).machines
    assert machine.running == ["trial/CF-2 · build · writer"]
    assert machine.cost == 1.5
    (checkout,) = machine.repositories
    assert (checkout.slots, checkout.sandbox, checkout.budget) == (3, False, 40)
    assert checkout.dependencies == "Main check recorded"
    assert checkout.main_status == "Passed"
    assert "check_revision" not in checkout.model_dump()
    probe.return_value = ("abc", tools, "different")
    [changed] = (await swarm.local_report()).repositories
    assert changed.main_status == "Unverified"
    assert changed.dependencies == "Current check settings unverified"
    probe.return_value = ("abc", tools, "rev")
    result.failed = True
    assert (await swarm.local_report()).repositories[0].main_status == "Failed"
    result.factory_id = "peer"
    assert (await swarm.local_report()).repositories[0].main_status == "Unverified"
    result.factory_id = ""
    monkeypatch.setattr(checks, "machine_incidents", AsyncMock(return_value={"trial"}))
    await swarm.publish()
    checkout = (await swarm.dashboard()).machines[0].repositories[0]
    assert checkout.environment_failed
    assert checkout.dependencies == "Check environment failed"
    probe.return_value = (None, tools, "rev")
    await swarm.publish()
    assert (
        "Default branch is unavailable"
        in (await swarm.dashboard()).machines[0].repositories[0].blockers
    )
    probe.side_effect = OSError(str(root))
    await swarm.publish()
    report = await swarm.dashboard()
    assert report.machines[0].repositories[0].blockers == ["Checkout or settings unavailable"]
    assert str(root) not in report.model_dump_json()


async def test_named_monitor_retries_after_disconnect_and_respects_cancellation(
    app: FastAPI, settings: Settings, uow: UnitOfWork, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = settings.model_copy(update={"factory_id": "worker"})
    swarm = SwarmService(app.state.services, uow, named)
    publish = AsyncMock(side_effect=[OSError("disconnected"), None, asyncio.CancelledError()])
    monkeypatch.setattr(swarm, "publish", publish)
    monkeypatch.setattr("code_factory.follower.service.swarm.REPORT_INTERVAL", 0)
    with pytest.raises(asyncio.CancelledError):
        await swarm.monitor()
    assert publish.await_count == 3


async def test_local_preflight_distinguishes_setup_failure_from_missing_tools(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:

    checks = app.state.services.get(CheckService)
    local = app.state.services.get(SwarmService)
    issues = AsyncMock(side_effect=[{"api"}, set(), set(), set()])
    missing = EnvironmentReport(found=(), missing=("dotnet",), advice=())
    ready = EnvironmentReport(found=("dotnet",), missing=(), advice=())
    monkeypatch.setattr(checks, "machine_incidents", issues)
    monkeypatch.setattr(
        checks,
        "readiness",
        AsyncMock(side_effect=[(None, ready, "a"), ("tip", missing, "a"), ("tip", ready, "a")]),
    )
    assert "Fix setup and verify again in Repositories" in await local.local_preflight("api")
    assert "Default branch" in await local.local_preflight("api")
    assert "dotnet" in await local.local_preflight("api")
    assert not await local.local_preflight("api")


async def test_groups_are_workspace_scoped_and_include_only_tracked_names(
    app: FastAPI, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    for name in ("web", "api"):
        await app.state.services.get(RepositoryService).track(make_repo(tmp_path, name))
    api = "/api/project-groups"
    group = {"name": "Web and API", "repos": ["web", "api"]}
    assert (await client.post(api, json={**group, "repos": ["web", "unknown"]})).is_error
    assert (await client.post(api, json=group)).status_code == 201
    assert (await client.post(api, json=group)).status_code == 409
    assert (await client.get(api)).json() == [group]
    assert (await client.delete(api, params={"name": "Web and API"})).is_success
    assert not (await client.get(api)).json()

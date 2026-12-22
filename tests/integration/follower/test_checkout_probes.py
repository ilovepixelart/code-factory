"""Repository inspections share bounded host probes, never a previous report."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI

from code_factory.checks.models import EnvironmentReport
from code_factory.checks.service import CheckService
from code_factory.follower.service.probes import PROBES, CheckoutProbes
from code_factory.follower.service.swarm import SwarmService
from code_factory.git.service import GitService
from code_factory.repositories.service import RepositoryService
from code_factory.settings.models.config import RepositoryConfig
from code_factory.settings.service import SettingsService
from git_support import git, make_repo


async def test_readiness_uses_one_tracked_snapshot_and_just_the_refs(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    repos = services.get(RepositoryService)
    checks = services.get(CheckService)
    swarm = services.get(SwarmService)
    runner = services.get(GitService)._runner
    roots = [make_repo(tmp_path, name) for name in ("gamma", "beta", "alpha")]
    for root in roots:
        folder = root / ".code-factory"
        folder.mkdir(exist_ok=True)
        (folder / "config.toml").write_text(
            "[checks]\nmain='true'\ncommand='true'\nfast='true'\n[agents]\nsandbox=false\n"
        )
        await repos.track(root)
    listed = AsyncMock(wraps=repos.list)
    monkeypatch.setattr(repos, "list", listed)
    before = runner.calls
    report = await swarm.local_report()
    listed.assert_awaited_once()
    assert runner.calls - before == len(roots) * 2
    assert [r.name for r in report.repositories] == ["alpha", "beta", "gamma"]
    assert all(r.gates == ["Quick", "Ticket", "Main"] for r in report.repositories)
    for root, checkout in zip(reversed(roots), report.repositories, strict=True):
        assert checkout.commit == git(root, "rev-parse", "origin/main")
    assert str(tmp_path) not in report.model_dump_json()
    assert "check_revision" not in report.model_dump_json()
    state = checks._policy.places()
    (roots[0] / ".nvmrc").write_text("v22.1.0")
    tracked = {r.name: r for r in roots}
    excluded, pin = await checks._policy.inspection("gamma", tracked)
    assert set(roots) <= set(excluded)
    assert pin is not None
    assert pin.strip() == "v22.1.0"
    assert checks._policy.places() == state


async def test_overlapping_scans_share_the_limit_and_keep_one_failure_local(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    probes = CheckoutProbes(services)
    roots = {str(i): tmp_path / str(i) for i in range(PROBES + 2)}
    monkeypatch.setattr(
        services.get(SettingsService), "load", AsyncMock(return_value=RepositoryConfig())
    )
    full = asyncio.Event()
    release = asyncio.Event()
    count = peak = 0
    tools = EnvironmentReport(found=("git",), missing=(), advice=())

    async def probe(
        name: str, _config: object, snapshot: dict[str, Path]
    ) -> tuple[str, EnvironmentReport, str]:
        nonlocal count, peak
        assert snapshot == roots
        count += 1
        peak = max(count, peak)
        try:
            if count == PROBES:
                full.set()
            await release.wait()
            if name == "1":
                raise OSError("private detail")
            return name, tools, "revision"
        finally:
            count -= 1

    monkeypatch.setattr(services.get(CheckService), "readiness", probe)
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        cancelled = group.create_task(probes.scan(roots))
        await full.wait()
        remaining = group.create_task(probes.scan(roots))
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        release.set()
    result = remaining.result()
    assert peak == PROBES
    assert count == 0
    assert [r.name for r in result] == list(roots)
    assert result[1].blockers == ["Checkout or settings unavailable"]
    assert all(r.commit == r.name and not r.blockers for r in result if r.name != "1")
    assert await probes.scan({}) == []

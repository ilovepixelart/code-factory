"""Owner diagnostics use the same worker registry as the scheduled passes."""

import asyncio
from typing import cast
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from code_factory.delivery.models import PassReport as DeliveryReport
from code_factory.delivery.models import Tracker
from code_factory.delivery.module import module as delivery_module
from code_factory.delivery.ports import Switches
from code_factory.delivery.service import DeliveryService
from code_factory.follower.models import PassReport as FollowerReport
from code_factory.follower.module import module as follower_module
from code_factory.follower.service import FollowerService, Leader
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.errors import (
    DatabaseBusyError,
    DatabaseUnavailableError,
    UnavailableError,
)
from code_factory.platform.services import Services

PATH = "/api/health/workers"


def _workers(response: httpx.Response) -> dict[str, dict[str, object]]:
    assert response.status_code == 200
    return {worker["name"]: worker for worker in response.json()["workers"]}


async def test_delivery_reports_a_partial_pass_failure_and_a_retryable_intake_failure(
    offline_app: FastAPI, offline_client: httpx.AsyncClient
) -> None:
    tasks = cast("BackgroundTasks", offline_app.state.resources.tasks)
    services = cast("Services", offline_app.state.services)
    delivery = Mock(spec=DeliveryService)
    passed, intake = asyncio.Event(), asyncio.Event()

    async def pass_() -> DeliveryReport:
        passed.set()
        return DeliveryReport(steps={"refresh_pulls": "failed"}, failed_steps=("refresh_pulls",))

    async def intake_() -> list[str]:
        intake.set()
        raise UnavailableError("private backend detail")

    delivery.run_pass = pass_
    delivery.poll_intake = intake_
    services.add(DeliveryService, delivery)
    assert delivery_module.background is not None

    async with tasks.run():
        delivery_module.background(services, tasks)
        async with asyncio.timeout(2):
            await passed.wait()
            await intake.wait()
        response = await offline_client.get(PATH)
        workers = _workers(response)
        assert workers["delivery-pass"]["last_failure"] == ["refresh_pulls"]
        assert workers["delivery-intake"]["last_failure"] == ["UnavailableError"]
        for name in ("delivery-pass", "delivery-intake"):
            worker = workers[name]
            assert worker["state"] == "running"
            assert worker["last_failure_at"] is not None
            assert worker["last_success_at"] is None
        assert "private backend detail" not in response.text

    stopped = _workers(await offline_client.get(PATH))
    assert stopped["delivery-pass"]["state"] == "stopped"
    assert stopped["delivery-pass"]["stopped_at"] is not None
    assert stopped["delivery-intake"]["state"] == "stopped"

    passed.clear()
    intake.clear()

    async def good_pass() -> DeliveryReport:
        passed.set()
        return DeliveryReport(steps={"refresh_pulls": "1 read"})

    async def good_intake() -> list[str]:
        intake.set()
        return []

    delivery.run_pass = good_pass
    delivery.poll_intake = good_intake
    async with tasks.run(), asyncio.timeout(2):
        delivery_module.background(services, tasks)
        await passed.wait()
        await intake.wait()
        resumed = _workers(await offline_client.get(PATH))
        for name in ("delivery-pass", "delivery-intake"):
            worker = resumed[name]
            assert worker["state"] == "running"
            assert worker["last_failure_at"] == stopped[name]["last_failure_at"]
            assert worker["last_success_at"] is not None
            assert worker["stopped_at"] is None


def _repository_switches(
    outage: UnavailableError,
    healthy_repository: Switches,
    healthy_cancelled: asyncio.Event,
    *,
    shared_outage: bool,
) -> AsyncMock:
    healthy_started = asyncio.Event()

    async def switches(repository: str) -> Switches:
        if repository == "down":
            if shared_outage:
                await healthy_started.wait()
            raise outage
        if shared_outage:
            healthy_started.set()
            try:
                await asyncio.Future()
            finally:
                healthy_cancelled.set()
        return healthy_repository

    return AsyncMock(side_effect=switches)


@pytest.mark.parametrize(
    ("error", "failure"),
    [
        (DatabaseBusyError, ["DatabaseBusyError"]),
        (DatabaseUnavailableError, ["DatabaseUnavailableError"]),
        (UnavailableError, []),
    ],
)
@pytest.mark.parametrize("failure_at", ["repository", "tracker"])
async def test_scheduled_intake_reports_shared_database_failures_and_defers_provider_errors(
    offline_app: FastAPI,
    offline_client: httpx.AsyncClient,
    error: type[UnavailableError],
    failure: list[str],
    failure_at: str,
) -> None:
    tasks = cast("BackgroundTasks", offline_app.state.resources.tasks)
    services = cast("Services", offline_app.state.services)
    ports = Mock()
    ports.tickets.candidates = AsyncMock(return_value=[])
    ports.tickets.reconcile_intake_links = AsyncMock()
    down = Tracker.model_validate({"kind": "jira", "url": "https://jira.example", "key": ""})
    healthy = Tracker.model_validate({"kind": "linear", "url": "https://linear.example", "key": ""})
    healthy_repository = Switches(trackers=(healthy,))
    outage = error("private backend detail")
    healthy_cancelled = asyncio.Event()
    if failure_at == "repository":
        ports.places.names = AsyncMock(return_value=["down", "healthy"])
        ports.places.switches = _repository_switches(
            outage, healthy_repository, healthy_cancelled, shared_outage=bool(failure)
        )
        intake_results = [["CF-2"]]
    else:
        ports.places.names = AsyncMock(return_value=["healthy"])
        ports.places.switches = AsyncMock(return_value=Switches(trackers=(down, healthy)))
        intake_results = [outage, ["CF-2"]]

    delivery = DeliveryService(Mock(), ports, Mock())
    delivery.run_pass = AsyncMock(return_value=DeliveryReport(steps={}))
    delivery._recover_intake = AsyncMock()
    delivery._tracker_intake = AsyncMock(side_effect=intake_results)
    poll = delivery.poll_intake
    completed = asyncio.Event()

    async def intake_(repository: str | None = None) -> list[str]:
        try:
            return await poll(repository)
        finally:
            completed.set()

    delivery.poll_intake = intake_
    services.add(DeliveryService, delivery)
    assert delivery_module.background is not None

    async with tasks.run(), asyncio.timeout(2):
        delivery_module.background(services, tasks)
        await completed.wait()
        response = await offline_client.get(PATH)
        worker = _workers(response)["delivery-intake"]
        assert worker["state"] == "running"
        assert worker["last_failure"] == failure
        assert (worker["last_failure_at"] is not None) == bool(failure)
        assert (worker["last_success_at"] is None) == bool(failure)
        assert "private backend detail" not in response.text
        if failure:
            ports.tickets.reconcile_intake_links.assert_not_awaited()
            if failure_at == "repository":
                assert healthy_cancelled.is_set()
        else:
            delivery._tracker_intake.assert_awaited_with("healthy", healthy)
            ports.tickets.reconcile_intake_links.assert_awaited_once_with("healthy")


async def test_follower_distinguishes_standby_leadership_errors_and_completed_passes(
    offline_app: FastAPI, offline_client: httpx.AsyncClient
) -> None:
    tasks = cast("BackgroundTasks", offline_app.state.resources.tasks)
    services = cast("Services", offline_app.state.services)
    follower = FollowerService(Mock(), Mock(), Mock())
    leader = Mock(spec=Leader)
    milestones = [asyncio.Event() for _ in range(4)]
    turns = iter(enumerate(milestones[:3]))

    async def lead() -> bool:
        turn, advanced = next(turns)
        advanced.set()
        if turn == 1:
            raise UnavailableError("leadership cannot be read")
        return turn > 1

    passes: list[tuple[str, ...]] = []

    async def run_pass(steps: tuple[str, ...] = ()) -> FollowerReport:
        passes.append(steps)
        if steps == ("start_queued",):
            milestones[3].set()
        return FollowerReport(steps={"observe": "1 observed"})

    leader.lead = lead
    follower.run_pass = run_pass
    services.add(FollowerService, follower)
    services.add(Leader, leader)
    assert follower_module.background is not None

    async with tasks.run(), asyncio.timeout(4):
        follower_module.background(services, tasks)
        await milestones[0].wait()
        standby = _workers(await offline_client.get(PATH))["follower"]
        assert standby["state"] == "running"
        assert standby["last_success_at"] is None
        assert standby["last_failure_at"] is None

        follower.wake()
        await milestones[1].wait()
        failed = _workers(await offline_client.get(PATH))["follower"]
        assert failed["last_failure"] == ["leadership"]
        assert failed["last_success_at"] is None

        follower.wake()
        await milestones[3].wait()
        assert len(passes) == 2
        assert passes[0]
        assert "start_queued" not in passes[0]
        recovered = _workers(await offline_client.get(PATH))["follower"]
        assert recovered["last_success_at"] is not None
        assert recovered["last_failure_at"] == failed["last_failure_at"]

    assert _workers(await offline_client.get(PATH))["follower"]["state"] == "stopped"

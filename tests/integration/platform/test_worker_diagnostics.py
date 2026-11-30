"""Owner diagnostics use the same worker registry as the scheduled passes."""

import asyncio
from typing import cast
from unittest.mock import Mock

import httpx
from fastapi import FastAPI

from code_factory.delivery.models import PassReport as DeliveryReport
from code_factory.delivery.module import module as delivery_module
from code_factory.delivery.service import DeliveryService
from code_factory.follower.models import PassReport as FollowerReport
from code_factory.follower.module import module as follower_module
from code_factory.follower.service import FollowerService, Leader
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.errors import UnavailableError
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

    async def run_pass() -> FollowerReport:
        milestones[3].set()
        return FollowerReport(steps={"observe": "1 observed"})

    leader.lead = lead
    follower.run_pass = run_pass  # ty: ignore[invalid-assignment]  # no arguments from the loop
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
        recovered = _workers(await offline_client.get(PATH))["follower"]
        assert recovered["last_success_at"] is not None
        assert recovered["last_failure_at"] == failed["last_failure_at"]

    assert _workers(await offline_client.get(PATH))["follower"]["state"] == "stopped"

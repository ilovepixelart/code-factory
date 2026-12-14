"""Deadlines for queue work exclude only bounded setup time."""

import asyncio

import pytest

from code_factory.platform.deadlines import dispatch_timeout, setup_time


async def test_setup_gets_its_own_budget_but_does_not_donate_unused_time() -> None:
    entered = False

    async def run() -> None:
        nonlocal entered
        async with dispatch_timeout(0.05):
            with setup_time(10):
                await asyncio.sleep(0.1)
            entered = True
            await asyncio.sleep(1)

    with pytest.raises(TimeoutError):
        await run()
    assert entered


async def test_a_stuck_setup_does_not_disable_the_watchdog() -> None:
    async def run() -> None:
        async with dispatch_timeout(0.02):
            with setup_time(0.02):
                await asyncio.sleep(1)

    with pytest.raises(TimeoutError):
        await run()


async def test_manual_setup_does_not_change_the_callers_deadline() -> None:
    async with asyncio.timeout(1) as caller:
        before = caller.when()
        with setup_time(600):
            await asyncio.sleep(0)
            assert caller.when() == before

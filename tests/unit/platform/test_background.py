import asyncio
import logging

import pytest

from code_factory.platform.background import BackgroundTasks, background_tasks


async def test_a_task_is_referenced_while_it_runs_and_cancelled_at_shutdown() -> None:
    started = asyncio.Event()

    async def forever() -> None:
        started.set()
        await asyncio.Event().wait()

    async with background_tasks() as tasks:
        task = tasks.start("probe", forever)
        await started.wait()
        assert tasks.names == ["probe"]
        assert not task.done()
    assert task.cancelled()
    assert tasks.names == []


async def test_a_failing_task_is_logged_and_does_not_stop_its_sibling(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sibling_finished = asyncio.Event()

    async def fails() -> None:
        msg = "boom"
        raise RuntimeError(msg)

    async def sibling() -> None:
        await asyncio.sleep(0.05)
        sibling_finished.set()

    async with background_tasks() as tasks:
        tasks.start("fails", fails)
        tasks.start("sibling", sibling)
        await asyncio.wait_for(sibling_finished.wait(), timeout=2)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR] == [
        "background task fails failed"
    ]


async def test_a_running_name_is_refused_and_shutdown_still_ends_every_task() -> None:
    async def forever() -> None:
        await asyncio.Event().wait()

    async with asyncio.timeout(2):
        async with background_tasks() as tasks:
            first = tasks.start("poller", forever)
            with pytest.raises(ValueError, match="background task poller is already running"):
                tasks.start("poller", forever)
            assert tasks.names == ["poller"]
    assert first.cancelled()


async def test_a_name_can_be_reused_once_its_task_has_finished() -> None:
    async def once() -> None:
        return

    async with background_tasks() as tasks:
        first = tasks.start("job", once)
        await first
        second = tasks.start("job", once)
        await second
    assert first is not second


async def test_a_task_cannot_start_before_the_application_runs() -> None:
    async def never() -> None:
        pytest.fail("the task must not run")

    with pytest.raises(RuntimeError, match="cannot start background task early: the application"):
        BackgroundTasks().start("early", never)


async def test_retains_last_success_and_failure_after_a_task_stops() -> None:
    async def fails_after_one_pass() -> None:
        tasks.report("worker")(())
        raise RuntimeError("raw exception contents stay out of status")

    async with background_tasks() as tasks:
        assert tasks.status("worker").state == "not_started"
        task = tasks.start("worker", fails_after_one_pass)
        assert tasks.status("worker").state == "running"
        await task

    status = tasks.status("worker")
    assert status.state == "stopped"
    assert status.started_at is not None
    assert status.last_success_at is not None
    assert status.last_failure_at is not None
    assert status.stopped_at is not None
    assert (
        status.started_at <= status.last_success_at <= status.last_failure_at <= status.stopped_at
    )
    assert status.last_failure == ("RuntimeError",)


async def test_cancelling_before_the_worker_starts_still_reports_it_stopped() -> None:
    async def never() -> None:
        pytest.fail("the worker was cancelled before it could start")

    async with background_tasks() as tasks:
        task = tasks.start("worker", never)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    status = tasks.status("worker")
    assert status.state == "stopped"
    assert status.stopped_at is not None
    assert status.last_success_at is None
    assert status.last_failure_at is None


async def test_overlapping_lifespan_cannot_cancel_the_active_owners_tasks() -> None:
    async def wait() -> None:
        await asyncio.Event().wait()

    async with background_tasks() as tasks:
        first = tasks.start("poller", wait)
        with pytest.raises(RuntimeError, match="already running"):
            async with tasks.run():
                pass
        assert not first.cancelling()
        second = tasks.start("keeper", wait)
    assert first.cancelled()
    assert second.cancelled()

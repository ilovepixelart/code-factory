"""Collecting ended runs: the exit file, the log's facts, the side effects once and in order."""

import asyncio
import signal
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from code_factory.platform.errors import ConflictError, NotFoundError
from code_factory.runs.adapters import files
from code_factory.runs.models import BUILD_UNVERIFIED_CODE, SPAWN_FAILED_CODE, Run, StartupEvent
from code_factory.runs.ports import Given, Limit, LogUsage, TicketFacts
from code_factory.runs.repository import RunEnd, RunRepository
from code_factory.runs.service import RunService
from code_factory.runs.service.neighbours import AgentsAdapter
from runs_fakes import Fakes
from runs_values import NOW, FakeClock, a_run


async def started(runs: RunService, facts: TicketFacts) -> Run:
    return (await runs.start(facts.id)).runs[0]


async def wait_for_exit(runs: RunService, run: Run) -> None:
    for _ in range(200):
        if runs.exit_path(run.id).exists():
            return
        await asyncio.sleep(0.05)
    pytest.fail("the run never wrote its exit file")


async def test_a_collection_ends_a_run_with_the_code_its_wrapper_recorded(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository, clock: FakeClock
) -> None:
    fakes.agents.script = "exit 3"
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    clock.advance(10)
    (ended,) = await runs.collect()
    assert ended.run.id == run.id
    assert (ended.run.exit_code, ended.run.ended_at) == (3, NOW + timedelta(seconds=10))
    assert ended.stopped is False
    kept = await run_repo.get(run.id)
    assert kept is not None
    assert kept.settled_at == NOW + timedelta(seconds=10)
    tail = fakes.calls.log[fakes.calls.log.index("event:run.ended") :]
    assert tail[:3] == ["event:run.ended", "fetch_back", "end_claim"]
    assert [e[1] for e in fakes.tickets.events] == ["run.started", "run.ended"]
    assert fakes.calls.log.count("revoke") == 1


async def test_a_run_still_running_is_left_alone(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.script = "sleep 30"
    run = await started(runs, facts)
    assert await runs.collect() == []
    kept = await run_repo.get(run.id)
    assert kept is not None
    assert kept.exit_code is None


@pytest.mark.parametrize(
    "case", [("kill -9 $$", -signal.SIGKILL), ("exit 1", 1), ("exit 0", 0)], ids=str
)
async def test_a_process_that_ended_without_an_exit_file_is_recorded_with_its_return_code(
    runs: RunService, fakes: Fakes, facts: TicketFacts, case: tuple[str, int]
) -> None:
    command, code = case
    fakes.agents.argv = ("/bin/sh", "-c", command)
    (run,) = (await runs.start(facts.id, stage="spec")).runs
    for _ in range(100):
        if await runs.collect():
            break
        await asyncio.sleep(0.05)
    assert (await runs.get(run.id)).exit_code == code
    assert run.pid not in runs._registry.pids()


async def test_an_adopted_process_that_is_gone_without_an_exit_file_is_unknown(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.argv = ("/bin/sh", "-c", "kill -9 $$")
    run = await started(runs, facts)
    for _ in range(100):
        if runs._registry.returncode(run.pid or 0) is not None:  # the held process
            break
        await asyncio.sleep(0.05)
    runs._registry.detach_all()  # a restarted board holds nothing
    assert [e.run.id for e in await runs.collect()] == [run.id]
    kept = await run_repo.get(run.id)
    assert kept is not None
    assert kept.exit_code == -1


async def test_the_logs_reported_cost_is_recorded_as_reported(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    fakes.agents.usage = LogUsage(cost=0.12, input_tokens=100, output_tokens=50, model="b")
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    assert (ended.run.cost, ended.run.cost_estimated, ended.run.tokens, ended.run.model) == (
        0.12,
        False,
        150,
        "b",
    )


async def test_tokens_priced_by_the_agent_are_an_estimate_when_the_log_states_no_cost(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    fakes.agents.given_value = Given(
        agent="writer",
        runtime="claude",
        model="m1",
        connection="c",
        fingerprint="f",
        input_price=3.0,
        output_price=15.0,
    )
    fakes.agents.usage = LogUsage(input_tokens=1_200_000, output_tokens=300_000)
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    assert ended.run.cost == pytest.approx(8.10)
    assert ended.run.cost_estimated is True


async def test_tokens_with_no_price_and_no_stated_cost_leave_the_cost_unknown(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    fakes.agents.usage = LogUsage(input_tokens=10, output_tokens=5)
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    assert (ended.run.cost, ended.run.tokens) == (None, 15)


async def test_the_commits_a_run_made_are_recorded_and_it_is_not_uncommitted(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    fakes.trees.heads = ["head0", "head1"]
    fakes.trees.new_commits = ["c1", "c2"]
    fakes.trees.dirty = True
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    assert (ended.run.commits, ended.run.uncommitted) == (["c1", "c2"], False)


async def test_a_run_that_changed_files_and_committed_nothing_is_uncommitted(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    fakes.trees.dirty = True
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    assert (ended.run.commits, ended.run.uncommitted) == ([], True)


@pytest.mark.parametrize("case", [(None, 3600), (NOW.timestamp() + 10 + 60, 300)])
async def test_a_run_that_ended_on_a_usage_limit_waits_for_the_reset_or_the_floor(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    clock: FakeClock,
    case: tuple[float | None, int],
) -> None:
    reset, seconds = case
    fakes.agents.script = "exit 1"
    fakes.agents.limit = Limit(reset=reset)
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    clock.advance(10)
    (ended,) = await runs.collect()
    assert ended.run.limited_until == clock.now + timedelta(seconds=seconds)
    assert ended.limit_until == ended.run.limited_until
    assert "run.limited" in [e[1] for e in fakes.tickets.events]


async def test_an_invalid_harness_reset_still_settles_and_persists_the_configured_wait(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(type(fakes.agents), "usage_limit", AgentsAdapter.usage_limit)
    fakes.agents.script = """cat <<'LOG'
{"type":"rate_limit_event","rate_limit_info":{"status":"rejected","resetsAt":1000000000000000}}
{"type":"result","is_error":true,"result":"Quota exceeded"}
LOG
exit 1"""
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    clock.advance(10)
    await runs.collect()
    kept = await runs.get(run.id)
    assert kept.settled_at == clock.now
    assert kept.limited_until == clock.now + timedelta(hours=1)
    assert await runs.collect() == []
    assert [event[1] for event in fakes.tickets.events].count("run.limited") == 1


async def test_two_passes_at_once_run_each_side_effect_once(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    first, second = await asyncio.gather(runs.collect(), runs.collect())
    assert len(first) + len(second) == 1
    assert [e[1] for e in fakes.tickets.events].count("run.ended") == 1
    assert fakes.calls.log.count("revoke") == 1


async def test_a_crash_between_the_end_and_its_side_effects_repeats_them_at_the_next_pass(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.script = "exit 0"
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    await run_repo.end(run.id, RunEnd(exit_code=0, ended_at=NOW))  # ended, never settled
    assert [r.id for r in await run_repo.unsettled()] == [run.id]
    await runs.collect()
    assert await run_repo.unsettled() == []
    assert [e[1] for e in fakes.tickets.events].count("run.ended") == 1
    await runs.collect()
    assert fakes.calls.log.count("revoke") == 1


async def test_a_refused_fetch_back_is_told_on_the_ticket(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "exit 0"
    fakes.trees.refusal = "the clone holds a file past the limit"
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    await runs.collect()
    refused = [e for e in fakes.tickets.events if e[1] == "branch_refused"]
    assert len(refused) == 1
    assert refused[0][3]["reason"] == "the clone holds a file past the limit"


async def test_a_run_whose_process_was_never_recorded_is_ended_unknown_after_a_minute(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository
) -> None:
    await run_repo.insert(
        a_run(facts.number, "aaaaaaaaaaaa", started_at=NOW - timedelta(seconds=61))
    )
    await run_repo.insert(
        a_run(None, "bbbbbbbbbbbb", stage="coordinate", started_at=NOW - timedelta(seconds=59))
    )
    ended = await runs.collect()
    assert [e.run.id for e in ended] == ["aaaaaaaaaaaa"]
    assert ended[0].run.exit_code == -1
    assert "never recorded a process" in ended[0].run.halted
    kept = await run_repo.get("bbbbbbbbbbbb")
    assert kept is not None
    assert kept.exit_code is None


async def test_a_fetch_back_that_fails_is_told_on_the_ticket_and_the_run_still_settles(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.script = "exit 0"
    fakes.trees.fetch_error = NotFoundError("no tree cf-1-0 is recorded for sample")
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    assert ended.run.settled_at is not None
    refused = [e for e in fakes.tickets.events if e[1] == "branch_refused"]
    assert [e[3]["reason"] for e in refused] == ["no tree cf-1-0 is recorded for sample"]
    assert fakes.calls.log.count("end_claim") == 1
    assert await run_repo.unsettled() == []


async def test_oversized_exit_status_does_not_block_the_next_run(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository
) -> None:
    first = a_run(facts.number, "aaaaaaaaaaaa", started_at=NOW - timedelta(minutes=2))
    second = a_run(None, "bbbbbbbbbbbb", stage="coordinate", started_at=NOW - timedelta(minutes=1))
    for run, code in ((first, str(2**31)), (second, "3")):
        await run_repo.insert(run)
        path = runs.exit_file_of(run)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code)
    ended = await runs.collect()
    assert [(e.run.id, e.run.exit_code) for e in ended] == [(first.id, -1), (second.id, 3)]
    assert await run_repo.unsettled() == []


async def test_one_exit_read_error_allows_other_runs_to_settle_and_is_retried(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = a_run(facts.number, "aaaaaaaaaaaa", started_at=NOW - timedelta(minutes=2))
    second = a_run(None, "bbbbbbbbbbbb", stage="coordinate", started_at=NOW - timedelta(minutes=1))
    await run_repo.insert(first)
    await run_repo.insert(second)

    async def read_exit(path: Path) -> int:
        if path == runs.exit_file_of(first):
            raise OSError("temporary read error")
        return 3

    with monkeypatch.context() as patch:
        patch.setattr(files, "read_exit", read_exit)
        assert [e.run.id for e in await runs.collect()] == [second.id]
    assert (await runs.get(second.id)).settled_at == NOW
    assert (await runs.get(first.id)).exit_code is None
    assert [e.run.id for e in await runs.collect()] == [first.id]


async def test_restarted_collector_sees_exit_published_during_liveness_check(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = a_run(facts.number, pid=12345, stage="spec")
    await run_repo.insert(run)
    path = runs.exit_file_of(run)
    path.parent.mkdir(parents=True, exist_ok=True)

    async def finished(_target: object) -> bool:
        path.write_text("0")
        return False

    monkeypatch.setattr(runs._registry, "alive", finished)
    (ended,) = await runs.collect()
    assert ended.run.exit_code == 0


async def test_fast_exit_waits_for_pid_registration_before_settlement(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository
) -> None:
    run = a_run(facts.number, stage="spec")
    await run_repo.insert(run)
    path = runs.exit_file_of(run)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("0")
    assert await runs.collect() == []
    assert await run_repo.set_pid(run.id, 12345, NOW)
    (ended,) = await runs.collect()
    assert ended.run.exit_code == 0
    assert not ended.run.halted
    assert await runs.collect() == []


async def test_formatter_failure_prevents_handoff_and_records_the_reason(
    runs: RunService, fakes: Fakes, facts: TicketFacts, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.agents.script = "exit 0"
    fakes.trees.heads = ["head0", "head1"]
    fakes.trees.new_commits = ["head1"]
    formatter = AsyncMock(side_effect=ConflictError("formatter did not complete"))
    monkeypatch.setattr(fakes.flow, "format_build", formatter)
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    (ended,) = await runs.collect()
    formatter.assert_awaited_once()
    assert ended.run.exit_code == BUILD_UNVERIFIED_CODE
    assert ended.run.halted == "formatter did not complete"
    assert not fakes.flow.calls


async def test_missing_executable_reaches_startup_log(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = "echo 'claude: not found in the absolute folders of PATH'; exit 127"
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    await runs.collect()
    (event,) = runs.startup_log
    assert event.ticket == facts.id
    assert event.source == "Launch"
    assert "claude: not found" in event.reason


async def test_queue_hold_retains_the_failed_attempt(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.script = """echo '{"type":"error","message":"Login expired"}'; exit 1"""
    run = await started(runs, facts)
    await wait_for_exit(runs, run)
    await runs.collect()
    (failure,) = runs.startup_log
    assert failure.run_id == run.id
    runs.record_startup(failure.model_copy(update={"source": "Queue", "reason": "On hold"}))
    hold, _ = await runs.startup_details()
    assert "Login expired" in hold.diagnostic


async def test_hold_recovers_redacted_output_from_another_factory(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository
) -> None:
    run = a_run(facts.number, "aaaaaaaaaaaa", started_at=NOW)
    await run_repo.insert(run)
    await run_repo.end(
        run.id,
        RunEnd(exit_code=3, ended_at=NOW),
        shared_tail='{"type":"turn.failed","error":{"message":"Model unavailable"}}',
    )
    runs.record_startup(
        StartupEvent(
            at=NOW,
            ticket=facts.id,
            repository=run.repository,
            stage=run.stage,
            source="Queue",
            reason="On hold",
            run_id=run.id,
        )
    )
    (hold,) = await runs.startup_details()
    assert hold.diagnostic == "Agent exited with code 3. Model unavailable"


async def test_a_queue_hold_recovers_a_launch_failure_without_a_process_log(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository
) -> None:
    run = a_run(facts.number, "aaaaaaaaaaaa", started_at=NOW)
    await run_repo.insert(run)
    end = RunEnd(exit_code=SPAWN_FAILED_CODE, ended_at=NOW, halted="Missing CLI token=fakeonly")
    await run_repo.end(run.id, end)
    runs.record_startup(
        StartupEvent(
            at=NOW,
            ticket=facts.id,
            repository=run.repository,
            stage=run.stage,
            source="Queue",
            reason="On hold",
            run_id=run.id,
        )
    )
    (hold,) = await runs.startup_details()
    assert "Missing CLI" in hold.diagnostic
    assert "fakeonly" not in hold.diagnostic
    assert "-258" not in hold.diagnostic

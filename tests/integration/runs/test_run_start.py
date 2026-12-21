import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
    DatabaseBusyError,
    DatabaseUnavailableError,
    StaleDispatchError,
    UnavailableError,
)
from code_factory.runs.adapters.processes import ProcessRegistry
from code_factory.runs.models import SPAWN_FAILED_CODE, Repair, StartOptions
from code_factory.runs.ports import Given, Settings, TicketFacts
from code_factory.runs.repository import HaltRepository, RunEnd, RunRepository
from code_factory.runs.service import RunService, starting
from runs_fakes import Fakes
from runs_values import NOW, a_run, at


async def test_a_start_records_a_run_with_the_process_it_spawned(
    runs: RunService, facts: TicketFacts, tmp_path: Path
) -> None:
    started = await runs.start(facts.id)
    (run,) = started.runs
    assert (run.stage, run.agent, run.model, run.connection) == ("build", "writer", "m1", "c")
    assert run.ticket_id == facts.number
    assert run.ticket_key == facts.id
    assert run.repository == "sample"
    assert run.exit_code is None
    assert run.pid is not None
    assert run.pid_started_at is not None
    assert (run.head, run.instructions, run.memory_digest) == (
        "head0",
        "d1d1d1d1d1d1",
        "m3m3m3m3m3m3",
    )
    assert Path(run.worktree) == tmp_path / "tree-0"
    assert run.log == str(tmp_path / "state" / "runs" / f"{run.id}.log")
    assert len(run.id) == 12
    assert int(run.id, 16) >= 0


async def test_a_start_claims_then_probes_then_makes_the_tree_before_the_process(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.teams.lease_id = 14
    await runs.start(facts.id)
    assert fakes.flow.prepared == [facts.id]
    assert fakes.flow.verified == [(facts.id, "head0")]
    assert fakes.calls.log == [
        f"claim:{facts.id}:build",
        "probe",
        "tree",
        "memory",
        "token",
        "launch",
        "attach",
        "event:run.started",
    ]


@pytest.mark.parametrize("lost_after_error", [False, True])
async def test_a_displaced_preparation_cannot_launch_or_release_the_replacement(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    monkeypatch: pytest.MonkeyPatch,
    *,
    lost_after_error: bool,
) -> None:
    entered = asyncio.Event()
    fakes.teams.lease_id = 23
    beats: list[tuple[str, int]] = []

    async def setup(_repository: str, _ticket_id: str, _attempt: int) -> None:
        entered.set()
        await asyncio.Event().wait()

    async def beat(ticket_id: str, lease_id: int) -> bool:
        await entered.wait()
        beats.append((ticket_id, lease_id))
        if len(beats) == 1:
            return True
        if lost_after_error:
            raise UnavailableError("temporary database error")
        return False

    monkeypatch.setattr(starting, "START_BEAT_S", 0)
    monkeypatch.setattr(fakes.trees, "start", setup)
    monkeypatch.setattr(fakes.teams, "beat_start", beat)

    with pytest.raises(ConflictError, match="the ticket's starting claim changed"):
        await runs.start(facts.id)

    assert beats == [(facts.id, 23), (facts.id, 23)]
    assert fakes.agents.plans == []
    assert fakes.teams.ended_with == [None]


async def test_a_failed_spec_check_blocks_build_before_it_takes_a_claim(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.flow.prepare_error = ConflictError("the expected assertion did not fail")

    with pytest.raises(ConflictError, match="the expected assertion did not fail"):
        await runs.start(facts.id)

    assert fakes.agents.plans == []
    assert fakes.calls.log == []
    fakes.flow.prepare_error = None
    assert (await runs.start(facts.id)).runs


async def test_a_changed_spec_head_after_preflight_blocks_launch_and_releases_the_claim(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.flow.verify_error = ConflictError("a sealed test changed")

    with pytest.raises(ConflictError, match="a sealed test changed"):
        await runs.start(facts.id)

    assert fakes.agents.plans == []
    assert "launch" not in fakes.calls.log
    fakes.flow.verify_error = None
    assert (await runs.start(facts.id)).runs


@pytest.mark.parametrize("after", ["review", "build"])
async def test_a_completed_spec_proof_refreshes_the_ticket_before_claiming(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    monkeypatch: pytest.MonkeyPatch,
    after: str,
) -> None:
    async def complete(ticket_id: str) -> bool:
        fakes.tickets.facts_by_id[ticket_id] = facts.model_copy(update={"column": after})
        return True

    monkeypatch.setattr(fakes.flow, "prepare_build", complete)

    if after == "review":
        with pytest.raises(ConflictError, match="ticket changed stage while its spec checks ran"):
            await runs.start(facts.id)
        assert fakes.calls.log == []
    else:
        assert (await runs.start(facts.id)).runs[0].stage == "build"
        assert fakes.flow.verified == [(facts.id, "head0")]


async def test_the_run_token_lives_as_long_as_the_run_may_plus_five_minutes(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.given_value = Given(
        agent="writer",
        runtime="claude",
        model="m1",
        connection="c",
        fingerprint="f1",
        max_seconds=100,
    )
    await runs.start(facts.id)
    await runs.start(facts.id, options=StartOptions(attempt=1))
    assert [t[4] for t in fakes.tokens.issued] == [400, 400]
    assert fakes.tokens.issued[0][1:4] == (facts.number, "build", "sample")
    assert [plan.timeout_s for plan in fakes.agents.plans] == [100, 100]


async def test_without_an_agent_limit_the_repositorys_run_timeout_sets_the_token_life(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.config.value = Settings(run_timeout_s=1200)
    await runs.start(facts.id)
    assert fakes.tokens.issued[0][4] == 1500
    assert fakes.agents.plans[0].timeout_s == 1200


async def test_the_run_is_announced_on_the_ticket(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    (run,) = (await runs.start(facts.id)).runs
    (_, kind, run_id, data) = fakes.tickets.events[0]
    assert (kind, run_id) == ("run.started", run.id)
    assert data["stage"] == "build"
    assert data["agent"] == "writer"


async def test_the_plan_the_agents_module_builds_the_command_from_names_the_run(
    runs: RunService, fakes: Fakes, facts: TicketFacts, tmp_path: Path
) -> None:
    (run,) = (
        await runs.start(facts.id, options=StartOptions(permissions="bypassPermissions"))
    ).runs
    (plan,) = fakes.agents.plans
    assert (plan.run_id, plan.stage, plan.permissions) == (run.id, "build", "bypassPermissions")
    assert plan.exit_file == tmp_path / "state" / "runs" / f"{run.id}.exit"
    assert plan.log == Path(run.log)
    assert plan.token == "tok-secret"  # noqa: S105
    assert "tok-secret" not in repr(plan)


async def test_a_start_is_refused_while_agents_are_halted(
    runs: RunService, fakes: Fakes, facts: TicketFacts, uow: UnitOfWork
) -> None:
    async with uow() as session:
        await HaltRepository(session).halt("owner", NOW)
    with pytest.raises(
        ConflictError,
        match="agents are stopped; resume them on the board or with code-factory resume",
    ):
        await runs.start(facts.id)
    assert fakes.calls.log == []


async def test_an_unknown_permission_mode_is_refused(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    with pytest.raises(BadRequestError, match="unknown permission mode"):
        await runs.start(facts.id, options=StartOptions(permissions="yolo"))
    assert fakes.calls.log == []


async def test_a_split_run_starts_only_with_the_prompt_the_split_command_gives(
    runs: RunService, facts: TicketFacts
) -> None:
    with pytest.raises(
        ConflictError,
        match="a split run starts only from code-factory split, which gives its prompt",
    ):
        await runs.start(facts.id, stage="split")
    started = await runs.start(facts.id, stage="split", options=StartOptions(prompt="split it"))
    assert started.runs[0].stage == "split"


async def test_a_merged_ticket_has_nothing_for_an_agent_to_do(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"column": "merged"})
    with pytest.raises(ConflictError, match="nothing for an agent to do at merged"):
        await runs.start(facts.id)
    assert fakes.calls.log == []


@pytest.mark.parametrize(
    ("blockers", "sentence"),
    [
        (("CF-7",), "blocked by CF-7, which is not done"),
        (("CF-7", "CF-8"), "blocked by CF-7, CF-8, which are not done"),
    ],
)
async def test_unfinished_blockers_refuse_a_start_with_their_ids(
    runs: RunService, fakes: Fakes, facts: TicketFacts, blockers: tuple[str, ...], sentence: str
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"blockers": blockers})
    with pytest.raises(ConflictError, match=sentence):
        await runs.start(facts.id)
    assert fakes.calls.log == []


async def test_the_default_stage_is_the_tickets_column(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"column": "spec"})
    (run,) = (await runs.start(facts.id)).runs
    assert run.stage == "spec"


async def test_a_claim_refusal_leaves_nothing_behind(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.teams.refusal = "CF-1 is claimed by another agent"
    with pytest.raises(ConflictError, match="claimed by another agent"):
        await runs.start(facts.id)
    assert await run_repo.active() == []
    assert fakes.calls.log == [f"claim:{facts.id}:build"]


async def test_a_failed_model_check_refuses_and_gives_the_claim_back(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.given_value = fakes.agents.given_value.model_copy(
        update={"refusal": "agent writer: its model check failed"}
    )
    with pytest.raises(ConflictError, match="its model check failed"):
        await runs.start(facts.id)
    assert await run_repo.active() == []
    assert fakes.calls.log[-1] == "end_claim"
    assert "probe" not in fakes.calls.log


async def test_settings_that_changed_while_the_probe_waited_refuse_the_start(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.changed_after_probe = fakes.agents.given_value.model_copy(
        update={"fingerprint": "f2"}
    )
    with pytest.raises(
        ConflictError,
        match="settings changed while the start waited on its model's server; start it again",
    ):
        await runs.start(facts.id)
    assert await run_repo.active() == []
    assert fakes.calls.log[-1] == "end_claim"
    assert "tree" not in fakes.calls.log


async def test_a_spent_ticket_budget_refuses_with_both_amounts(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"budget": "4"})
    await run_repo.insert(a_run(facts.number, "aaaaaaaaaaaa", cost=4.5, attempt=0))
    await run_repo.end("aaaaaaaaaaaa", RunEnd(exit_code=0, ended_at=at(1), cost=4.5))
    with pytest.raises(ConflictError, match=r"budget reached \(\$4\.50 of \$4\.00\)"):
        await runs.start(facts.id)
    assert fakes.calls.log[-1] == "end_claim"
    assert "tree" not in fakes.calls.log


async def test_a_spent_month_refuses_with_the_months_sentence(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.config.value = Settings(monthly_budget_usd=5.0)
    await run_repo.insert(
        a_run(
            None, "aaaaaaaaaaaa", stage="coordinate", cost=5.0, started_at=NOW - timedelta(days=1)
        )
    )
    with pytest.raises(
        ConflictError,
        match=r"the repository's budget for 2026-11 is reached \(\$5\.00 of \$5\.00\)",
    ):
        await runs.start(facts.id)


async def test_the_runs_cap_is_the_least_remainder_of_the_budgets(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"budget": "10"})
    fakes.config.value = Settings(monthly_budget_usd=5.0)
    await run_repo.insert(a_run(facts.number, "aaaaaaaaaaaa", attempt=0, cost=4.0))
    await run_repo.end("aaaaaaaaaaaa", RunEnd(exit_code=0, ended_at=at(1), cost=4.0))
    await runs.start(facts.id)
    assert fakes.agents.plans[0].remaining == pytest.approx(1.0)


async def test_a_tree_that_cannot_be_made_leaves_no_run_and_gives_the_claim_back(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.trees.fail_start = ConflictError("the tree is linked")
    with pytest.raises(ConflictError, match="the tree is linked"):
        await runs.start(facts.id)
    assert await run_repo.active() == []
    assert fakes.calls.log[-1] == "end_claim"


async def test_a_second_start_of_a_running_ticket_is_refused_and_the_first_run_goes_on(
    runs: RunService, facts: TicketFacts, run_repo: RunRepository
) -> None:
    (first,) = (await runs.start(facts.id)).runs
    with pytest.raises(ConflictError, match="an agent is already running on this ticket"):
        await runs.start(facts.id)
    assert [r.id for r in await run_repo.active()] == [first.id]


async def test_a_command_that_cannot_be_built_ends_the_run_unknown_and_gives_everything_back(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.launch_error = UnavailableError(
        "the board could not find its own interpreter's path, so it starts no run"
    )
    with pytest.raises(UnavailableError, match="could not find its own interpreter's path"):
        await runs.start(facts.id)
    assert await run_repo.active() == []
    (ended,) = await run_repo.for_ticket(facts.number)
    assert ended.exit_code == SPAWN_FAILED_CODE
    assert "interpreter's path" in ended.halted
    assert fakes.calls.log[-2:] == ["revoke", "end_claim"]


@pytest.mark.parametrize("error", [DatabaseBusyError, DatabaseUnavailableError])
async def test_database_failure_while_building_a_command_does_not_blame_the_agent(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    error: type[UnavailableError],
) -> None:
    fakes.agents.launch_error = error("database interrupted")
    with pytest.raises(error, match="database interrupted"):
        await runs.start(facts.id)
    (ended,) = await run_repo.for_ticket(facts.number)
    assert ended.exit_code == -1
    assert fakes.calls.log[-2:] == ["revoke", "end_claim"]


async def test_a_board_that_cannot_launch_refuses_before_it_makes_the_tree(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.refusal = "runs start only on a served board: run code-factory serve"

    with pytest.raises(UnavailableError, match="runs start only on a served board"):
        await runs.start(facts.id)

    assert "tree" not in fakes.calls.log
    assert await run_repo.for_ticket(facts.number) == []
    assert fakes.calls.log[-1] == "end_claim"


async def test_a_failed_start_removes_the_tree_it_made_and_the_branch_it_recorded(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.trees.made = True
    fakes.agents.launch_error = UnavailableError("no command")

    with pytest.raises(UnavailableError, match="no command"):
        await runs.start(facts.id)

    assert fakes.calls.log[-4:] == [
        "revoke",
        "remove_tree",
        f"clear_branch:{facts.id}",
        "end_claim",
    ]


async def test_a_failed_start_keeps_a_branch_the_ticket_had_before(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"branch": "feat/x"})
    fakes.trees.made = True
    fakes.agents.launch_error = UnavailableError("no command")

    with pytest.raises(UnavailableError, match="no command"):
        await runs.start(facts.id)

    assert fakes.calls.log[-3:] == ["revoke", "remove_tree", "end_claim"]


async def test_a_failed_start_leaves_a_tree_it_found(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.launch_error = UnavailableError("no command")

    with pytest.raises(UnavailableError, match="no command"):
        await runs.start(facts.id)

    assert "remove_tree" not in fakes.calls.log
    assert not any(c.startswith("clear_branch") for c in fakes.calls.log)


async def test_a_program_that_does_not_start_ends_the_run_unknown_with_its_token_revoked(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.argv = ("/no/such/program",)
    with pytest.raises(UnavailableError, match="cannot start /no/such/program"):
        await runs.start(facts.id)
    (ended,) = await run_repo.for_ticket(facts.number)
    assert (ended.exit_code, ended.pid) == (SPAWN_FAILED_CODE, None)
    assert "revoke" in fakes.calls.log
    assert fakes.calls.log[-1] == "end_claim"
    assert "event:run.started" not in fakes.calls.log


async def test_a_failed_review_start_settles_without_touching_a_reused_workspace(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.argv = ("/no/such/program",)
    with pytest.raises(UnavailableError, match="cannot start"):
        await runs.start(facts.id, stage="review")
    (ended,) = await run_repo.for_ticket(facts.number)
    fakes.trees.refusal = "different run owns this checkout"
    await runs.collect()
    assert (await runs.get(ended.id)).settled_at is not None
    assert "event:run.ended" in fakes.calls.log
    assert not {"fetch_back", "save", "event:branch_refused"}.intersection(fakes.calls.log)
    assert not fakes.flow.calls
    (failure,) = await runs.startup_details()
    assert failure.source == "Launch"
    assert "cannot start /no/such/program" in failure.reason


async def test_invalid_command_arguments_count_as_a_launch_failure(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.argv = ("/bin/echo", "invalid\x00argument")
    with pytest.raises(UnavailableError, match="cannot start"):
        await runs.start(facts.id)
    (ended,) = await run_repo.for_ticket(facts.number)
    assert ended.exit_code == SPAWN_FAILED_CODE
    assert "invalid" not in ended.halted


async def _fail_after_spawn(*_: object, **__: object) -> None:
    raise ConflictError("could not record start")


async def test_a_lost_claim_before_spawn_launches_no_process(
    runs: RunService, fakes: Fakes, facts: TicketFacts, registry: ProcessRegistry
) -> None:
    fakes.teams.attach_error = StaleDispatchError("the claim changed")
    with pytest.raises(StaleDispatchError):
        await runs.start(facts.id)
    assert not registry.pids()
    assert fakes.teams.ended_with == [None]


async def test_a_failure_after_the_spawn_stops_the_process_and_undoes_the_start(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    registry: ProcessRegistry,
) -> None:
    fakes.tickets.record_event = _fail_after_spawn
    with pytest.raises(ConflictError, match="could not record start"):
        await runs.start(facts.id)
    (ended,) = await run_repo.for_ticket(facts.number)
    assert (ended.exit_code, ended.halted) == (-1, "could not record start")
    assert ended.pid is not None
    assert registry.returncode(ended.pid) is not None
    assert fakes.calls.log[-2:] == ["revoke", "end_claim"]


async def test_a_failure_before_the_run_is_attached_gives_the_whole_claim_back(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.agents.launch_error = UnavailableError("no command")
    with pytest.raises(UnavailableError):
        await runs.start(facts.id)
    assert fakes.teams.ended_with == [None]


@pytest.fixture
def tickets_failing(fakes: Fakes) -> None:
    async def down(*_: object, **__: object) -> None:
        msg = "the ticket history is down"
        raise UnavailableError(msg)

    fakes.tickets.record_event = down


async def test_a_failure_after_the_run_is_attached_gives_back_the_claim_of_that_run(
    runs: RunService, fakes: Fakes, facts: TicketFacts, tickets_failing: None
) -> None:
    assert tickets_failing is None
    with pytest.raises(UnavailableError, match="the ticket history is down"):
        await runs.start(facts.id)
    (run_id,) = [e for e in fakes.teams.ended_with if e is not None]
    assert len(run_id) == 12


async def test_a_start_that_a_halt_ended_before_its_process_was_recorded_leaves_no_process(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    registry: ProcessRegistry,
) -> None:
    async def halt_ends_the_row() -> None:
        (row,) = await run_repo.active()
        await run_repo.end(row.id, RunEnd(exit_code=-15, ended_at=NOW))

    stop = AsyncMock(wraps=registry.stop)
    fakes.agents.during_launch = halt_ends_the_row
    with (
        patch.object(registry, "stop", stop),
        pytest.raises(ConflictError, match="agents are stopped"),
    ):
        await runs.start(facts.id)
    stop.assert_awaited_once()
    assert registry.returncode(stop.await_args_list[0].args[0].pid) is not None
    assert not registry.pids()


async def test_a_process_whose_start_time_ps_cannot_read_still_has_its_pid_recorded(
    runs: RunService,
    facts: TicketFacts,
    registry: ProcessRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unreadable(pid: int) -> None:  # noqa: ARG001
        return None

    monkeypatch.setattr(registry._ps, "start_time", unreadable)  # the `ps` that failed
    (run,) = (await runs.start(facts.id)).runs
    assert run.pid in registry.pids()
    assert run.pid_started_at is None


async def test_parallel_attempts_start_one_run_each_under_one_claim_and_share_the_budget(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "3", "budget": "10"})
    await run_repo.insert(a_run(facts.number, "aaaaaaaaaaaa", attempt=0, cost=4.0))
    await run_repo.end("aaaaaaaaaaaa", RunEnd(exit_code=0, ended_at=at(1), cost=4.0))
    started = await runs.start(facts.id)
    assert [run.attempt for run in started.runs] == [1, 2, 3]
    assert len({run.id for run in started.runs}) == 3
    assert fakes.calls.log.count(f"claim:{facts.id}:build") == 1
    assert [plan.remaining for plan in fakes.agents.plans] == [pytest.approx(2.0)] * 3
    assert [Path(run.worktree).name for run in started.runs] == ["tree-1", "tree-2", "tree-3"]


async def test_one_attempt_started_alone_shares_the_budget_by_the_attempt_count(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "3", "budget": "6"})
    started = await runs.start(facts.id, options=StartOptions(attempt=2))
    assert [run.attempt for run in started.runs] == [2]
    assert fakes.agents.plans[0].remaining == pytest.approx(2.0)


async def test_attempts_are_started_for_a_build_only(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "3"})
    started = await runs.start(facts.id, stage="spec")
    assert [run.attempt for run in started.runs] == [0]


async def test_a_later_attempt_that_fails_ends_only_itself_and_leaves_the_earlier_ones(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    registry: ProcessRegistry,
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "3"})
    fakes.trees.fail_attempt = 2
    fakes.trees.fail_start = UnavailableError("no room for a tree")
    with pytest.raises(UnavailableError, match="no room for a tree"):
        await runs.start(facts.id)
    active = await run_repo.active()
    assert [run.attempt for run in active] == [1]
    assert registry.returncode(active[0].pid or 0) is None
    assert "end_claim" not in fakes.calls.log


async def test_a_first_attempt_that_fails_gives_the_claim_back_and_starts_no_other(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "3"})
    fakes.trees.fail_start = UnavailableError("no room for a tree")
    with pytest.raises(UnavailableError):
        await runs.start(facts.id)
    assert await run_repo.active() == []
    assert fakes.calls.log.count("end_claim") == 1
    assert fakes.calls.log.count("tree") == 1


async def test_a_ticket_ready_to_start_has_no_refusal(runs: RunService, facts: TicketFacts) -> None:
    assert await runs.start_refusal(facts.id) is None


async def test_the_refusal_names_a_halt_before_anything_else(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.teams.refusal = "the team has nobody for build"
    await runs.stop_all("cli")
    assert await runs.start_refusal(facts.id) == (
        "agents are stopped; resume them on the board or with code-factory resume"
    )


async def test_the_refusal_names_a_running_agent_before_the_teams_sentence(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    await runs.start(facts.id)
    fakes.teams.refusal = "the team has nobody for build"
    assert await runs.start_refusal(facts.id) == "an agent is already running on this ticket"


async def test_the_refusal_is_the_teams_sentence_for_the_stage_asked(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.teams.refusal = "the team has nobody for review"
    assert await runs.start_refusal(facts.id, "review") == "the team has nobody for review"


async def test_asking_for_a_refusal_claims_and_starts_nothing(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    await runs.start_refusal(facts.id)
    assert fakes.calls.log == []
    assert await run_repo.active() == []


async def test_a_repair_refuses_to_run_on_a_different_head(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    repair = Repair(head="older", reason="ci", task="Fix the failed check.")
    with pytest.raises(ConflictError, match="head changed"):
        await runs.start(facts.id, options=StartOptions(repair=repair))

    assert not fakes.flow.reservations
    assert "event:run.started" not in fakes.calls.log


async def test_a_failed_spawn_releases_its_repair_round(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.agents.argv = ("/no/such/program",)
    repair = Repair(head="head0", reason="ci", task="Fix the failed check.")
    with pytest.raises(UnavailableError, match="cannot start /no/such/program"):
        await runs.start(facts.id, options=StartOptions(repair=repair))

    (ended,) = await run_repo.for_ticket(facts.number)
    assert fakes.flow.reservations == [(facts.id, repair, ended.id)]
    assert fakes.flow.released == [(facts.id, ended.id)]
    history = await runs.card_runs([facts.id])
    assert [run.state for run in history[facts.id]] == ["failed"]


async def test_cancelled_spawn_does_not_count_as_a_failure(
    runs: RunService, facts: TicketFacts, registry: ProcessRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry, "spawn", AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        await runs.start(facts.id)
    history = await runs.card_runs([facts.id])
    assert [run.state for run in history[facts.id]] == ["stopped"]


async def test_a_repair_uses_one_build_run_and_passes_the_task_as_a_nudge(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "3"})
    repair = Repair(
        head="head0", reason="conflict", base_branch="release", task="Resolve conflicts."
    )

    (run,) = (await runs.start(facts.id, options=StartOptions(repair=repair))).runs

    assert run.attempt == 0
    assert fakes.flow.reservations == [(facts.id, repair, run.id)]
    assert fakes.flow.released == []
    assert f"repair_base:{facts.repository}:{facts.id.lower()}-0:release" in fakes.calls.log
    assert fakes.agents.plans[0].nudge == (
        f"{repair.task} Merge the prepared target commit {'a' * 40} into this branch."
    )


async def test_oversized_parallel_value_starts_the_default_run(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"parallel": "9" * 5000})
    (run,) = (await runs.start(facts.id)).runs
    assert run.attempt == 0
    assert run.pid is not None


async def test_failed_tree_cleanup_preserves_launch_error_and_releases_claim(
    runs: RunService, fakes: Fakes, facts: TicketFacts, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.trees.made = True
    fakes.agents.launch_error = UnavailableError("no command")
    monkeypatch.setattr(fakes.trees, "remove", AsyncMock(side_effect=OSError("disk unavailable")))
    with pytest.raises(UnavailableError, match="no command"):
        await runs.start(facts.id)
    assert fakes.calls.log[-1] == "end_claim"
    assert f"clear_branch:{facts.id}" not in fakes.calls.log


async def test_abandoned_run_retries_failed_token_revocation_during_settlement(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fakes.trees.made = True
    fakes.agents.launch_error = UnavailableError("no command")
    with monkeypatch.context() as patch:
        patch.setattr(fakes.tokens, "revoke", AsyncMock(side_effect=UnavailableError("auth busy")))
        with pytest.raises(UnavailableError, match="no command"):
            await runs.start(facts.id)
    assert fakes.calls.log[-1] == "end_claim"
    assert "remove_tree" in fakes.calls.log
    (pending,) = await run_repo.unsettled()
    assert pending.halted == "no command"
    await runs.collect()
    assert "revoke" in fakes.calls.log
    assert await run_repo.unsettled() == []


@pytest.mark.parametrize("ownership", [(False, False), (True, False), (True, True)])
async def test_failed_start_only_cleans_up_a_tree_while_it_still_holds_the_claim(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    monkeypatch: pytest.MonkeyPatch,
    ownership: tuple[bool, bool],
) -> None:
    owns_tree, owns_branch = ownership
    fakes.teams.lease_id = 23
    fakes.trees.made = True
    fakes.agents.launch_error = UnavailableError("no command")
    beat = AsyncMock(side_effect=[owns_tree, owns_branch])
    monkeypatch.setattr(fakes.teams, "beat_start", beat)
    with pytest.raises(UnavailableError, match="no command"):
        await runs.start(facts.id)
    beat.assert_awaited_with(facts.id, 23)
    assert ("remove_tree" in fakes.calls.log) == owns_tree
    assert (f"clear_branch:{facts.id}" in fakes.calls.log) == owns_branch
    assert fakes.calls.log[-1] == "end_claim"


async def test_lost_ownership_after_spawn_still_stops_and_revokes_the_failed_run(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    registry: ProcessRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fakes.teams.lease_id = 23
    fakes.trees.made = True
    fakes.tickets.record_event = _fail_after_spawn
    stop = AsyncMock(wraps=registry.stop)
    monkeypatch.setattr(registry, "stop", stop)
    monkeypatch.setattr(fakes.teams, "beat_start", AsyncMock(return_value=False))
    with pytest.raises(ConflictError, match="could not record start"):
        await runs.start(facts.id)
    stop.assert_awaited_once()
    assert registry.returncode(stop.await_args_list[0].args[0].pid) is not None
    assert not registry.pids()
    assert "remove_tree" not in fakes.calls.log
    assert f"clear_branch:{facts.id}" not in fakes.calls.log
    assert fakes.calls.log[-2:] == ["revoke", "end_claim"]


@pytest.mark.parametrize("stage", ["spec", "build", "review"])
async def test_blueprint_instructions_reach_the_selected_head_alongside_ticket_notes(
    runs: RunService, fakes: Fakes, facts: TicketFacts, stage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    guidance = AsyncMock(return_value="Verify the regression")
    monkeypatch.setattr(fakes.flow, "blueprint_guidance", guidance)
    await runs.start(facts.id, stage=stage, options=StartOptions(nudge="Keep this note"))
    guidance.assert_awaited_once_with(facts.id, stage, "head0")
    assert fakes.agents.plans[0].nudge == "Verify the regression\n\nKeep this note"


@pytest.mark.parametrize(
    "case",
    [("head0", None, True), ("other", None, False), ("head0", "custom", False)],
)
async def test_plain_restart_after_two_empty_builds(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    case: tuple[str, str | None, bool],
) -> None:
    base, prompt, diagnose = case
    for index in (1, 2):
        await run_repo.insert(
            a_run(
                facts.number,
                f"bbbbbbbbbbb{index}",
                stage="build",
                head=base,
                commits=[],
                attempt=0,
                exit_code=-257,
                started_at=at(index * 2),
                ended_at=at(index * 2 + 1),
                settled_at=at(index * 2 + 1),
            )
        )
    await runs.start(facts.id, options=StartOptions(prompt=prompt, nudge="Keep this note"))
    note = fakes.agents.plans[0].nudge or ""
    assert "Keep this note" in note
    assert ("Two consecutive attempts" in note) is diagnose
    data = fakes.tickets.events[0][3]
    assert (data.get("recovery_strategy") == "diagnose") is diagnose
    assert "retry_of" not in data


async def test_archived_ticket_refuses_manual_and_retry_starts(
    runs: RunService, facts: TicketFacts, fakes: Fakes
) -> None:
    fakes.tickets.facts_by_id[facts.id] = facts.model_copy(update={"archived": True})
    assert await runs.start_refusal(facts.id) is not None
    with pytest.raises(ConflictError, match="archived"):
        await runs.start(facts.id)


async def test_linked_build_records_inspection_before_diagnostic(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    previous = "abc000000001"
    await run_repo.insert(
        a_run(
            facts.number,
            previous,
            head="head0",
            commits=[],
            exit_code=-257,
            started_at=at(1),
            ended_at=at(2),
            settled_at=at(2),
        )
    )
    await runs.start(facts.id, options=StartOptions(retry_run=previous))
    assert "Inspect the current branch" in (fakes.agents.plans[0].nudge or "")
    event = fakes.tickets.events[0][3]
    assert event["recovery_strategy"] == "inspect"
    assert event["retry_of"] == previous


async def test_failed_launch_retains_a_bounded_masked_reason(
    runs: RunService,
    facts: TicketFacts,
    registry: ProcessRegistry,
    monkeypatch: pytest.MonkeyPatch,
    run_repo: RunRepository,
) -> None:
    detail = "cannot start: token=private-value " + ("x" * 750) + "\nsecond line"
    monkeypatch.setattr(registry, "spawn", AsyncMock(side_effect=UnavailableError(detail)))
    with pytest.raises(UnavailableError):
        await runs.start(facts.id)
    (ended,) = await run_repo.for_ticket(facts.number)
    assert ended.exit_code == SPAWN_FAILED_CODE
    assert ended.halted.startswith("cannot start: token=[redacted]")
    assert "private-value" not in ended.halted
    assert len(ended.halted) <= 500

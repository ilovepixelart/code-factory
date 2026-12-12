"""Shared PostgreSQL history constrains every ticket launch before creating a worktree."""

import pytest

from code_factory.platform.errors import ConflictError
from code_factory.runs.ports import Settings, TicketFacts
from code_factory.runs.repository import RunRepository
from code_factory.runs.service import RunService
from runs_fakes import Fakes
from runs_values import a_run, at


@pytest.mark.parametrize(
    "case",
    [
        (Settings(ticket_tokens=100), "ticket token budget reached"),
        (Settings(ticket_seconds=8), "ticket time budget too low"),
        (Settings(ticket_retries=0), "ticket retry budget exceeded"),
    ],
)
async def test_remote_history_blocks_preflight_and_claimed_start(
    runs: RunService,
    fakes: Fakes,
    facts: TicketFacts,
    run_repo: RunRepository,
    case: tuple[Settings, str],
) -> None:
    fakes.config.value, reason = case
    for index, stage in enumerate(("spec", "build")):
        await run_repo.insert(
            a_run(
                facts.number,
                f"bbbbbbbbbbb{index}",
                stage=stage,
                factory_id="another",
                agent="someone",
                tokens=50,
                exit_code=0,
                ended_at=at(4),
            )
        )
    assert reason in (await runs.start_refusal(facts.id) or "")
    with pytest.raises(ConflictError, match=reason):
        await runs.start(facts.id)
    assert fakes.calls.log[-1] == "end_claim"
    assert "tree" not in fakes.calls.log
    assert not fakes.agents.plans


async def test_admit_parallel_build_as_one_batch_and_bound_each_wrapper(
    runs: RunService, fakes: Fakes, facts: TicketFacts, run_repo: RunRepository
) -> None:
    fakes.config.value = Settings(attempts=3, ticket_seconds=20, ticket_retries=2)
    await run_repo.insert(
        a_run(facts.number, stage="spec", factory_id="another", exit_code=0, ended_at=at(4))
    )
    await runs.start(facts.id)
    assert [plan.timeout_s for plan in fakes.agents.plans] == [5, 5, 5]


async def test_over_budget_batch_never_starts_a_partial_build(
    runs: RunService, fakes: Fakes, facts: TicketFacts
) -> None:
    fakes.config.value = Settings(attempts=3, ticket_retries=1)
    with pytest.raises(ConflictError, match="retry budget exceeded"):
        await runs.start(facts.id)
    assert not fakes.agents.plans

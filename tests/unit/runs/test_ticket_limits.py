"""Cumulative ticket admission across stages and parallel batches."""

import pytest

from code_factory.runs.models import TicketLimits
from code_factory.runs.rules.budget import Allowance, ticket_allowance
from runs_values import a_run, at


def test_first_attempt_of_each_stage_is_free_but_repeats_share_one_pool() -> None:
    history = [a_run(1, "s", stage="spec"), a_run(1, "b")]
    limits = TicketLimits(retries=0)
    assert ticket_allowance(history, limits, "review", 1) == Allowance()
    assert ticket_allowance(history, limits, "spec", 1).refusal
    assert ticket_allowance(history, limits, "review", 2).refusal
    history.append(a_run(1, "b2"))
    assert ticket_allowance(history, TicketLimits(retries=1), "review", 1) == Allowance()
    assert ticket_allowance(history, TicketLimits(retries=1), "spec", 1).refusal


def test_time_is_pooled_before_rounding_and_dividing_across_processes() -> None:
    history = [a_run(1, "a", ended_at=at(0.4)), a_run(1, "b", ended_at=at(0.6))]
    assert ticket_allowance(history, TicketLimits(seconds=7), "build", 2).timeout == 3
    assert ticket_allowance(history, TicketLimits(seconds=2), "build", 2).refusal


@pytest.mark.parametrize("end", [None, at(-1)])
def test_missing_or_reversed_timing_blocks_only_a_time_limited_start(end: object) -> None:
    history = [a_run(1, ended_at=end)]
    assert ticket_allowance(history, TicketLimits(seconds=1), "build", 1).refusal
    assert ticket_allowance(history, TicketLimits(), "build", 1) == Allowance()


def test_missing_tokens_are_distinct_from_zero() -> None:
    limits = TicketLimits(tokens=10)
    assert "unknown" in ticket_allowance([a_run(1)], limits, "spec", 1).refusal
    assert ticket_allowance([a_run(1, tokens=0)], limits, "spec", 1) == Allowance()


def test_rebuilt_ticket_names_the_blocked_review_and_shared_limit() -> None:
    history = [a_run(1, "b"), a_run(1, "r", stage="review"), a_run(1, "b2")]
    held = ticket_allowance(history, TicketLimits(retries=1), "review", 1)
    assert held.refusal == (
        "ticket retry budget exceeded for Review (2 needed, 1 allowed). "
        "To continue, set ticket_retries to at least 2 under [agents]."
    )
    assert ticket_allowance(history, TicketLimits(retries=2), "review", 1) == Allowance()

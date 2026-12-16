"""Scheduling keeps operator constraints ahead of cost and success history."""

from dataclasses import replace

from code_factory.team.models import Ask, TeamAgent, TeamRun
from code_factory.team.rules import QueueRule, Team, pick

A = TeamAgent(name="a", roles=("build",))
B = TeamAgent(name="b", roles=("build",))


def sample(agent: TeamAgent, wins: int, cost: float | None) -> tuple[TeamRun, ...]:
    return tuple(
        TeamRun(
            id=f"{agent.name}{i}",
            ticket_id=f"CF-{i + 1}",
            agent=agent.name,
            stage="build",
            started_at=1,
            ended_at=2,
            exit_code=int(i >= wins),
            cost=cost,
        )
        for i in range(20)
    )


def test_routine_cost_and_complex_reliability_with_hard_constraints() -> None:
    runs = sample(A, 17, 2) + sample(B, 16, 1)
    ask = Ask(stage="build", key="CF-42", runs=runs, now=3)
    assert pick([A, B], {}, ask) == B
    assert pick([A, B], {}, replace(ask, labels="backend, complex")) == A
    assert pick([A, B], {"b": "CF-10"}, ask) == A
    assert pick([A, B], {}, replace(ask, runs=runs[:22])) == A
    assert pick([A, B], {}, replace(ask, now=86400)) == B
    assert pick([A, B], {}, replace(ask, now=90000)) == A
    assert pick([A, B], {}, replace(ask, runs=sample(A, 9, None) + sample(B, 16, 1))) == B
    assert pick([A, B], {}, replace(ask, runs=sample(A, 17, None) + sample(B, 16, 1))) == A
    plan = QueueRule(Team((A, B), runs, {}, 3))
    assert plan("CF-42", "build", "bug", "") == ""
    assert plan("CF-43", "build", "bug", "") == ""
    assert plan("CF-44", "build", "bug", "") == "a working CF-43"


def test_repository_history_overrides_global_only_with_comparable_samples() -> None:
    local = tuple(
        r.model_copy(update={"repository": "api", "model": "M"})
        for r in (*sample(A, 0, 1)[:3], *sample(B, 3, 1)[:3])
    )
    other = tuple(
        r.model_copy(update={"repository": "web", "model": "M"})
        for r in (*sample(A, 20, 1), *sample(B, 0, 1))
    )
    a, b = (agent.model_copy(update={"model": "m"}) for agent in (A, B))
    ask = Ask(stage="build", key="CF-42", repository="api", runs=local + other, now=3)
    assert pick([a, b], {}, ask) == b
    assert pick([a, b], {}, replace(ask, repository="web")) == a
    assert pick([a, b], {}, replace(ask, runs=local[:-1] + other)) == a
    changed = a.model_copy(update={"model": "replacement"})
    assert pick([changed, b], {}, ask) == changed
    plan = QueueRule(Team((a, b), ask.runs, {}, 3))
    assert plan("CF-42", "build", "bug", "", "api") == ""
    assert plan("CF-43", "build", "bug", "", "web") == ""
    assert plan("CF-44", "build", "bug", "", "api") == "a working CF-43"

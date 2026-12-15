"""Scores of suite runs, the report lines and the comparison of two setups."""

import shlex
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import PurePath

from code_factory.evals.models import Comparison, EvalRecord, Kind, Role, Setup


def scores(passes: Mapping[str, Sequence[bool]]) -> tuple[float, float, float]:
    """(pass@1, pass^k, pass@k) over tasks: mean share passed, all passed, some passed."""
    runs = [list(p) for p in passes.values() if p]
    if not runs:
        return 0.0, 0.0, 0.0
    n = len(runs)
    at_1 = sum(sum(r) / len(r) for r in runs) / n
    return at_1, sum(all(r) for r in runs) / n, sum(any(r) for r in runs) / n


def _program(runtime: str) -> str:
    if not runtime.strip():
        return "?"
    try:
        words = shlex.split(runtime)
    except ValueError:
        return ""
    return PurePath(words[0]).name if words else "?"


def setup_name(setup: Setup) -> str:
    """`[agent <a>: ]<program> <model> instructions <digest>[ with memory]`."""
    prefix = f"agent {setup.agent}: " if setup.agent else ""
    model = setup.model or "default model"
    memory = " with memory" if setup.memory else ""
    return f"{prefix}{_program(setup.runtime)} {model} instructions {setup.instructions}{memory}"


def _percent(share: float) -> str:
    return f"{share * 100:.0f}"


def _passes(record: EvalRecord) -> dict[str, list[bool]]:
    found: dict[str, list[bool]] = {}
    for run in sorted(record.task_runs, key=lambda r: (r.task_id, r.run_no)):
        if run.role is Role.BUILD:
            found.setdefault(run.task_id, []).append(bool(run.passed))
    return found


def _line(record: EvalRecord) -> str:
    name = setup_name(record.setup)
    cost = "cost unavailable" if record.cost is None else f"${record.cost:.2f}"
    if record.kind is Kind.REVIEW:
        return (
            f"{name} review: {record.runs} runs per task, caught {_percent(record.caught or 0)}%,"
            f" {record.false_findings or 0:.2f} false findings per clean run, {cost}"
        )
    at_k = record.pass_at_k if record.pass_at_k is not None else scores(_passes(record))[2]
    tokens = f", {record.tokens} tokens" if record.tokens is not None else ""
    return (
        f"{record.setup.stage}: {name}: {record.runs} runs per task,"
        f" pass@1 {_percent(record.pass_at_1 or 0)}%, pass@k {_percent(at_k)}%,"
        f" pass^k {_percent(record.pass_k or 0)}%{tokens}, {cost}"
    )


def report_lines(records: Sequence[EvalRecord]) -> list[str]:
    """One line per record, oldest first; only the newest record of a named agent."""
    newest: dict[str, int] = {}
    for index, record in enumerate(records):
        if record.setup.agent:
            newest[record.setup.agent] = index
    return [
        _line(r) for i, r in enumerate(records) if not r.setup.agent or newest[r.setup.agent] == i
    ]


def _builds(records: Sequence[EvalRecord]) -> list[EvalRecord]:
    return [r for r in records if r.kind is Kind.BUILD]


def pick_pair(
    records: Sequence[EvalRecord], agents: Sequence[str] = ()
) -> tuple[EvalRecord, EvalRecord] | str:
    """(baseline, candidate), or why there is nothing to compare."""
    builds = _builds(records)
    if agents:
        if len(agents) != 2:  # noqa: PLR2004  # a pair
            return "name two agents, each with --agent"
        chosen = []
        for agent in agents:
            theirs = [r for r in builds if r.setup.agent == agent]
            if not theirs:
                return f"has no recorded run of agent {agent}"
            chosen.append(theirs[-1])
        return chosen[0], chosen[1]
    if not builds:
        return "no recorded run"
    candidate = builds[-1]
    earlier = [r for r in builds[:-1] if r.setup != candidate.setup]
    if not earlier:
        return "runs of one setup only"
    return earlier[-1], candidate


def _shares(results: Mapping[str, list[bool]], tasks: set[str]) -> tuple[Fraction, Fraction]:
    passes = [results[t] for t in tasks]
    weight = Fraction(100, len(passes))
    return (
        sum(Fraction(sum(p), len(p)) for p in passes) * weight,
        sum(all(p) for p in passes) * weight,
    )


def _points(delta: Fraction) -> str:
    if delta and abs(delta) < 1:
        return f"{float(delta):+.3g}"
    return f"{round(delta):+d}"


def _benchmark_key(record: EvalRecord) -> tuple[str, int | None] | None:
    """The immutable task and scoring manifest, with its declared repetition count."""
    return (record.benchmark.revision, record.benchmark.k) if record.benchmark else None


def compare(records: Sequence[EvalRecord], agents: Sequence[str] = ()) -> Comparison:
    """Whether the candidate loses to the baseline on the tasks both ran."""
    pair = pick_pair(records, agents)
    if isinstance(pair, str):
        return Comparison(lines=(f"nothing to compare: {pair}",), loses=True)
    baseline, candidate = pair
    if _benchmark_key(baseline) != _benchmark_key(candidate):
        return Comparison(
            lines=("cannot compare: benchmark revision or repetition count differs or is missing",),
            loses=True,
        )
    before, after = _passes(baseline), _passes(candidate)
    tasks = before.keys() & after.keys()
    if not tasks:
        return Comparison(lines=("nothing to compare: share no task",), loses=True)
    unequal = sum(len(before[t]) != len(after[t]) for t in tasks)
    if unequal:
        return Comparison(
            lines=(f"cannot compare pass^k: unequal trial counts on shared tasks ({unequal})",),
            loses=True,
        )
    b1, bk = _shares(before, tasks)
    c1, ck = _shares(after, tasks)
    over = f"over {len(tasks)} tasks"
    lines = [
        f"baseline: {setup_name(baseline.setup)}: pass@1 {b1:.0f}%, pass^k {bk:.0f}% {over}",
        f"candidate: {setup_name(candidate.setup)}: pass@1 {c1:.0f}%, pass^k {ck:.0f}% {over}",
    ]
    if before.keys() != after.keys():
        lines.append(
            f"Excluded tasks outside the shared set: {len(before) - len(tasks)} baseline only, "
            f"{len(after) - len(tasks)} candidate only"
        )
    if c1 >= b1 and ck >= bk:
        lines.append(
            f"does not lose: pass@1 {_points(c1 - b1)} points, pass^k {_points(ck - bk)} points"
        )
        return Comparison(lines=tuple(lines), loses=False)
    lost = [f"pass@1 {_points(c1 - b1)} points"] if c1 < b1 else []
    lost += [f"pass^k {_points(ck - bk)} points"] if ck < bk else []
    lines.append("loses: " + ", ".join(lost))
    return Comparison(lines=tuple(lines), loses=True)

"""The demo's benchmark records: suite runs the Benchmarks page compares."""

import hashlib
from datetime import datetime, timedelta

from code_factory.evals.models import EvalRecord
from code_factory.evals.service import EvalService
from code_factory.sample.models.demo import DEMO_BUILD_BENCHMARKS, DEMO_REVIEW_BENCHMARK

REPOSITORY = "shop-api"
RUNNER = "demo-runner"


def _rate(count: int, of: int) -> float:
    return count / of


def _common(setup: tuple[str, str, str, str, int], now: datetime) -> dict[str, object]:
    name, agent, runtime, model, hours = setup
    revision = hashlib.sha256(name.encode()).hexdigest()
    return {
        "repository": REPOSITORY,
        "set_name": name,
        "recorded_at": now - timedelta(hours=hours),
        "receipt": f"demo/{name}/{agent}",
        "setup": {"runtime": runtime, "model": model, "agent": agent},
        "benchmark": {"revision": f"sha256:{revision}", "runner": RUNNER, "status": "completed"},
    }


def _cases(passed: int, failed: int) -> dict[str, int]:
    return {"passed": passed, "failed": failed, "skipped": 0, "cancelled": 0}


def _build_records(now: datetime) -> list[EvalRecord]:
    records = []
    for name, agent, runtime, model, hours, cost, tokens, tasks in DEMO_BUILD_BENCHMARKS:
        runs = len(next(iter(tasks.values())))
        passed = sum(sum(results) for results in tasks.values())
        fields = _common((name, agent, runtime, model, hours), now)
        fields["benchmark"] = {
            **fields["benchmark"],  # ty: ignore[invalid-argument-type]  # the dict built above
            "k": runs,
            "cases": _cases(passed, len(tasks) * runs - passed),
        }
        fields["setup"] = {**fields["setup"], "stage": "build"}  # ty: ignore[invalid-argument-type]  # the dict built above
        records.append(
            EvalRecord.model_validate(
                {
                    **fields,
                    "kind": "build",
                    "runs": runs,
                    "pass_at_1": _rate(sum(r[0] for r in tasks.values()), len(tasks)),
                    "pass_k": _rate(sum(all(r) for r in tasks.values()), len(tasks)),
                    "pass_at_k": _rate(sum(any(r) for r in tasks.values()), len(tasks)),
                    "cost": cost,
                    "tokens": tokens,
                    "task_runs": [
                        {"task_id": task, "run_no": at, "role": "build", "passed": ok}
                        for task, results in tasks.items()
                        for at, ok in enumerate(results, start=1)
                    ],
                }
            )
        )
    return records


def _review_record(now: datetime) -> EvalRecord:
    name, agent, runtime, model, hours, cost, tokens, escapes, clean = DEMO_REVIEW_BENCHMARK
    fields = _common((name, agent, runtime, model, hours), now)
    caught = sum(escapes.values())
    fields["benchmark"] = {
        **fields["benchmark"],  # ty: ignore[invalid-argument-type]  # the dict built above
        "cases": _cases(caught, len(escapes) - caught),
    }
    fields["setup"] = {**fields["setup"], "stage": "review"}  # ty: ignore[invalid-argument-type]  # the dict built above
    return EvalRecord.model_validate(
        {
            **fields,
            "kind": "review",
            "runs": 1,
            "caught": _rate(caught, len(escapes)),
            "false_findings": _rate(sum(clean.values()), len(clean)),
            "failed": 0,
            "cost": cost,
            "tokens": tokens,
            "task_runs": [
                {"task_id": task, "run_no": 1, "role": "escape", "passed": ok}
                for task, ok in escapes.items()
            ]
            + [
                {"task_id": task, "run_no": 1, "role": "clean", "blocking": count}
                for task, count in clean.items()
            ],
        }
    )


async def record_benchmarks(evals: EvalService, now: datetime) -> None:
    """Record two build setups of one set and a review setup, each a completed benchmark."""
    for record in [*_build_records(now), _review_record(now)]:
        await evals.record(record)

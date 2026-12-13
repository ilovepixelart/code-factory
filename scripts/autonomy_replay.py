"""Repeat the offline autonomy scenarios against local PostgreSQL and disposable Git remotes."""

import json
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from gate_delta import git

MERGE = "e2e/platform/test_review_merge.py::test_complete_spec_merges_checked_head_without_owner"
SHARED = "e2e/platform/test_shared_factory_recovery.py::test_"
FOLLOWER = "integration/follower/test_follower_cards.py::test_"
CASES = {
    "complete-spec": [MERGE],
    "missing-decision": [
        "integration/talk/test_talk_tools.py::test_asking_the_same_open_question_again_returns_it",
        FOLLOWER + "an_owner_answer_exposes_the_same_build_requirements_when_work_is_eligible",
    ],
    "empty-spec": [SHARED + "empty_spec_attempts_pause_across_boards_until_new_input"],
    "unverified-build": [
        "e2e/platform/test_build_review.py::test_unverified_build_recovers_with_a_committed_change"
    ],
    "missing-review": [
        FOLLOWER + "missing_review_submission_can_retry_only_once_and_on_the_same_head[exhausted]",
        FOLLOWER + "late_verdict_after_planning_cancels_review_retry",
        "unit/team/test_team_pick_rules.py::test_review_recovery_excludes_the_author_and_respects_other_model",
    ],
    "budget": [SHARED + "zero_retries_holds_the_ticket_across_all_boards"],
    "restart": [SHARED + "shared_dispatch_recovers_and_runs_the_next_batch"],
}
# The decision and review probes use service fixtures without a checkout.
CHECKOUT_CASES = {"complete-spec", "unverified-build", "empty-spec", "budget", "restart"}
SHARED_CASES = {"empty-spec", "budget", "restart"}
MAX_BYTES = 2_000_000


def results(report: Path) -> tuple[dict[str, float | None], dict[str, str]]:
    """Require exactly one result per selected test. A skipped check never counts as a pass."""
    if report.stat().st_size > MAX_BYTES:
        raise ValueError("Oversized autonomy report")
    rows = ET.parse(report).findall(".//testcase")  # noqa: S314  # bounded local pytest report
    times = {
        row.attrib["name"]: None
        if any(row.find(tag) is not None for tag in ("skipped", "error", "failure"))
        else float(row.attrib["time"])
        for row in rows
    }
    names = {node.split("::")[1] for group in CASES.values() for node in group}
    if times.keys() != names or len(rows) != len(names):
        raise ValueError("Incomplete or duplicate autonomy results")
    starts = {
        row.attrib["name"]: prop.attrib["value"]
        for row in rows
        for prop in row.findall("properties/property")
        if prop.get("name") == "initial"
    }
    return times, starts


def run(directory: Path, env: dict[str, str], output: Path) -> int:
    """Record each attempt, including failures, without invoking paid agents."""
    revision = git("rev-parse", "HEAD").stdout.decode().strip()
    nodes = [f"tests/{node}" for group in CASES.values() for node in group]
    baselines: dict[str, str] = {}
    passed = True
    with output.open("x", encoding="utf-8") as stream:
        for trial in range(1, 4):
            report = directory / f"autonomy-{trial}.xml"
            proc = subprocess.run(  # noqa: S603  # fixed local test list
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--no-cov",
                    "--tb=short",
                    f"--junitxml={report}",
                    *nodes,
                ],
                env=env,
                timeout=900,
                check=False,
            )
            passed &= proc.returncode == 0
            times, starts = results(report)
            for case, group in CASES.items():
                checks = {node: times[node.split("::")[1]] for node in group}
                ok = None not in checks.values()
                start = starts.get(group[0].split("::")[1])
                if case in CHECKOUT_CASES:
                    ok = ok and bool(start and baselines.setdefault(case, start) == start)
                passed &= ok
                record = {
                    "case": case,
                    "trial": trial,
                    "revision": revision,
                    "model": "simulated",
                    "initial": start,
                    "roster": "three local boards" if case in SHARED_CASES else "local fixtures",
                    "limits": {"ticket_retries": 0} if case == "budget" else "fixture defaults",
                    "passed": ok,
                    "check_seconds": checks,
                }
                print(json.dumps(record), file=stream, flush=True)
    return 0 if passed else 1

"""Exercise recovery on the same commit through the real check runner."""

from pathlib import Path

import pytest

from checks_support import write_config
from code_factory.checks.models import Verdict
from code_factory.checks.service import CheckService
from code_factory.tickets.models import Ticket
from code_factory.tickets.service import ActivityService


@pytest.mark.parametrize(
    ("message", "kind", "repair"),
    [
        ("npm error code EAI_AGAIN", "infrastructure", False),
        ("RERUN tests/test_a.py", "flaky", True),
        ("AssertionError: 1 != 2", "code", True),
    ],
)
async def test_only_reproducible_defects_dispatch_repairs(
    activity: ActivityService,
    checks: CheckService,
    started: Ticket,
    root: Path,
    message: str,
    kind: str,
    repair: bool,
) -> None:
    write_config(
        root,
        f"""[checks]
command = 'echo "{message}"; exit 1'
[agents]
sandbox = false
""",
    )
    check_id = await checks.start(started.id)
    await checks.run_now(check_id)
    row = await checks.get(check_id)
    assert row.verdict is Verdict.FAILED
    records = (await activity.list_activity(started.id, kinds=["checks"], limit=10)).items
    assert len(records) == (1 if kind == "code" else 2)
    assert all(r.data.get("outcome", "code") == kind for r in records)
    head = records[-1].data["commit"]
    assert await checks.repair_failures({started.id: head}) == ({started.id} if repair else set())


@pytest.mark.parametrize("flaky", [False, True])
async def test_success_after_retry_only_files_a_test_flake(
    checks: CheckService, started: Ticket, root: Path, activity: ActivityService, flaky: bool
) -> None:
    signal = "RERUN tests/test_a.py" if flaky else "npm error code EAI_AGAIN"
    marker = root.parent / "first-attempt"
    write_config(
        root,
        f"""[checks]
command = 'if [ ! -f {marker} ]; then touch {marker}; echo "{signal}"; exit 1; fi'
[agents]
sandbox = false
""",
    )
    check_id = await checks.start(started.id)
    await checks.run_now(check_id)
    assert (await checks.get(check_id)).verdict is Verdict.PASSED
    records = (await checks.records_of([started.id]))[started.id]
    assert [r.exit_code for r in records] == [1, 0]
    assert records[0].commit == records[1].commit
    assert (
        bool((await activity.list_activity(started.id, kinds=["flaky"], limit=10)).items) == flaky
    )

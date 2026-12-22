"""A repository inspection only resumes verification for its own current inputs."""

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from checks_support import REPO, write_config
from code_factory.checks.service import CheckService
from code_factory.platform.errors import NotFoundError
from git_support import git


async def test_inspecting_one_factory_does_not_recover_a_peers_check(
    checks: CheckService, root: Path, connection: AsyncConnection
) -> None:
    write_config(root, "[checks]\nmain = 'true'\n[agents]\nsandbox = false\n")
    check = await checks.start_main(REPO)
    assert (await checks.setup_report(REPO)).latest_check_id == check
    await connection.execute(
        text("update check_runs set factory_id='peer' where id=:id"), {"id": check}
    )
    assert (await checks.setup_report(REPO)).latest_check_id is None
    with pytest.raises(NotFoundError):
        await checks.setup_check(REPO, check)


async def test_inspection_does_not_attach_a_previous_commits_check(
    checks: CheckService, root: Path
) -> None:
    write_config(root, "[checks]\nmain = 'true'\n[agents]\nsandbox = false\n")
    check = await checks.start_main(REPO)
    await checks.run_now(check)
    git(root, "commit", "--allow-empty", "-m", "Advance the default branch")
    git(root, "push", "origin", "main")
    report = await checks.setup_report(REPO)
    assert report.commit != (await checks.setup_check(REPO, check)).commit
    assert report.latest_check_id is None

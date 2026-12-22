"""Keep recorded process IDs and claim heartbeat timestamps unchanged during browser tests."""

import asyncio
from unittest.mock import patch

from code_factory.app import main
from code_factory.follower.service import FollowerService
from code_factory.team.service import TeamService


async def hold(*_args: object, **_kwargs: object) -> None:
    await asyncio.Event().wait()


if __name__ == "__main__":
    with (
        patch("code_factory.runs.module.run_keeper", hold),
        patch.object(FollowerService, "run", hold),
        # The independent team keeper would refresh a deliberately stale active run's claim.
        patch.object(TeamService, "run_keeper", hold),
    ):
        raise SystemExit(main(["serve"]))

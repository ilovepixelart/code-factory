"""Serve recorded runs without reconciling their synthetic process IDs with local processes."""

import asyncio
from unittest.mock import patch

from code_factory.app import main
from code_factory.follower.service import FollowerService


async def hold(*_args: object, **_kwargs: object) -> None:
    await asyncio.Event().wait()


if __name__ == "__main__":
    with (
        patch("code_factory.runs.module.run_keeper", hold),
        patch.object(FollowerService, "run", hold),
    ):
        raise SystemExit(main(["serve"]))

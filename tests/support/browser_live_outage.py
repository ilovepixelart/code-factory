"""Serve the real app with team LISTEN reconnection held after its first disconnection."""

import asyncio
from typing import override
from unittest.mock import patch

from code_factory.app import main
from code_factory.platform.db.listen import ListenConnection


class HeldReconnect(ListenConnection):
    _attempted = False

    @override
    async def _listen_once(self) -> None:
        # The first attempt uses the real connection and delivers its loss callback.
        if self._attempted:
            await asyncio.Event().wait()
        self._attempted = True
        await super()._listen_once()


if __name__ == "__main__":
    with patch("code_factory.platform.web.live.ListenConnection", HeldReconnect):
        raise SystemExit(main(["serve"]))

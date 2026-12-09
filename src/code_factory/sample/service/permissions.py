"""The demo's permission requests: the answered ones, the adopted rule, and the one that waits."""

import asyncio
import itertools
from collections.abc import Mapping

from code_factory.platform.errors import NotFoundError
from code_factory.runs.service import PermissionService
from code_factory.sample.models.demo import DEMO_ANSWERED, DEMO_REPAIR, DEMO_RULE, DEMO_WAITING
from code_factory.sample.rules import run_id

HOLD_TASK = "demo-permission-request"
# After an answer the next request follows, so the inbox of a served demo always holds one.
ASK_AGAIN_S = 20.0
ANSWER_WITHIN_S = 30.0


def _call(command: str) -> dict[str, object]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


async def _answered(
    permissions: PermissionService, run: str, command: str, *, allow: bool, by: str
) -> None:
    """Ask as the run's hook does and answer as the owner does, the hook waiting meanwhile."""

    async def answer(request_id: str) -> None:
        await permissions.answer(request_id, allow=allow, by=by)

    async with asyncio.timeout(ANSWER_WITHIN_S):
        await permissions.request(run, _call(command), on_pending=answer)


async def record_answers(permissions: PermissionService, ids: Mapping[str, str], by: str) -> None:
    """Record each answered request on its ticket's build run, then adopt the rule they earned."""
    for title, command, allow in DEMO_ANSWERED:
        await _answered(permissions, run_id(ids[title], "build"), command, allow=allow, by=by)
    await permissions.adopt_rule(DEMO_RULE)


async def hold_request(permissions: PermissionService, pause_s: float = ASK_AGAIN_S) -> None:
    """Keep one request of the demo's repair run waiting for the owner while the board is served.

    A request is withdrawn when its waiter ends, so a pending one cannot be loaded as data. Each
    is asked as the run's hook asks; `pause_s` after its answer, or after nobody answered within
    the hook's wait, the next is asked. Returns at once on a board that holds no such run.
    """
    for command in itertools.cycle(DEMO_WAITING):
        try:
            await permissions.request(DEMO_REPAIR[1], _call(command))
        except NotFoundError:
            return
        await asyncio.sleep(pause_s)

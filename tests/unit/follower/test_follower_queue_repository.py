"""Queue plan writes keep the number of database round trips bounded."""

from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock

from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.follower.models import Planned
from code_factory.follower.repository import QueueRepository

NOW = datetime(2026, 11, 27, tzinfo=UTC)


async def test_a_queue_replacement_uses_one_upsert_for_all_changed_notes() -> None:
    session = AsyncMock(spec=AsyncSession)
    session.execute.side_effect = [
        [
            (1, "same", False, False, NOW),
            (2, "old", False, False, NOW),
            (3, "gone", True, False, NOW),
        ],
        None,
        None,
    ]
    repository = QueueRepository(cast("AsyncSession", session))

    await repository.replace(
        {
            "CF-1": Planned(id="CF-1", reason="same"),
            "CF-2": Planned(id="CF-2", reason="another job is running", waiting_for_capacity=True),
            "CF-4": Planned(id="CF-4", reason="new", requires_owner=True),
        },
        NOW,
    )

    _, deletion, upsert = [call.args[0].compile() for call in session.execute.await_args_list]
    assert deletion.params == {"ticket_number_1": [3], "factory_id_1": ""}
    assert upsert.params == {
        "factory_id_m0": "",
        "ticket_number_m0": 2,
        "note_m0": "another job is running",
        "waiting_for_capacity_m0": True,
        "planned_at_m0": NOW,
        "requires_owner_m0": False,
        "factory_id_m1": "",
        "ticket_number_m1": 4,
        "note_m1": "new",
        "waiting_for_capacity_m1": False,
        "planned_at_m1": NOW,
        "requires_owner_m1": True,
    }

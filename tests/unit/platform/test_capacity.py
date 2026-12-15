"""Connection headroom includes idle clients and cannot become negative."""

import pytest

from code_factory.platform.db.capacity import ConnectionCapacity


@pytest.mark.parametrize(
    ("clients", "unknown", "expected"),
    [(0, 0, 95), (80, 0, 15), (80, 7, 15), (95, 0, 0), (98, 0, 0)],
)
def test_ordinary_slot_upper_bound(clients: int, unknown: int, expected: int) -> None:
    snapshot = ConnectionCapacity(maximum=100, reserved=5, clients=clients, unknown=unknown)
    assert snapshot.headroom == expected

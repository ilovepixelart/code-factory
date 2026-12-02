"""Budget values persisted by current and older ticket writers."""

import pytest

from code_factory.platform.text.numbers import budget_amount


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("2.50", 2.5), ("0", 0), (" ", None), ("unknown", None), ("NaN", None), ("9" * 309, None)],
)
def test_read_stored_budget(raw: str, expected: float | None) -> None:
    assert budget_amount(raw) == expected

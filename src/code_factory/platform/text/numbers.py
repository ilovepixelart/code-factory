"""Canonical decimal values used in database-backed requests."""

import math
import re

MAX_BIGINT = 2**63 - 1
# ASCII digits with no sign, padding or underscore: `int()` accepts all of those, and `\d`
# without `re.ASCII` the digits of every script.
_WHOLE = re.compile(r"[1-9]\d*", re.ASCII)


def positive_bigint(text: str) -> int | None:
    """Read a canonical positive decimal that fits a PostgreSQL bigint."""
    if len(text) > len(str(MAX_BIGINT)) or _WHOLE.fullmatch(text) is None:
        return None
    number = int(text)
    return number if number <= MAX_BIGINT else None


def budget_amount(text: str) -> float | None:
    """A budget text as dollars; None when it is empty, not a number or not finite."""
    try:
        amount = float(text) if text.strip() else None
    except ValueError:
        return None
    return amount if amount is not None and math.isfinite(amount) else None

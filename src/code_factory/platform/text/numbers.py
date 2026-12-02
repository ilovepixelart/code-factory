"""Canonical decimal values used in database-backed requests."""

import math
import re
from decimal import Decimal, InvalidOperation

_MAX_MAGNITUDE = 30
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


def bounded_budget(text: str) -> Decimal | None:
    """Check the magnitude and decimal places of a syntactically validated budget."""
    try:
        value = Decimal(text)
        exponent = int(value.as_tuple().exponent)
        if value < 0 or abs(value.adjusted()) > _MAX_MAGNITUDE or -exponent > _MAX_MAGNITUDE:
            return None
    except InvalidOperation, OverflowError:
        return None
    return value


def ticket_attempts(text: str) -> int | None:
    """A ticket can request one through four attempts, optionally padded with zeros."""
    digits = text.strip().lstrip("0")
    return int(digits) if digits in ("1", "2", "3", "4") else None

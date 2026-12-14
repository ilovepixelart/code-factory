"""Factory references inferred from Git history may coexist with external tracker keys."""

import re

from code_factory.platform.text.numbers import positive_bigint

_BRANCH = re.compile(r"cf-([0-9]+)(?=$|[-_.])", re.ASCII | re.IGNORECASE)


def ticket_of(branch: str) -> str | None:
    """Accept a native key in the last path segment, optionally followed by a slug."""
    found = _BRANCH.match(branch.rsplit("/", 1)[-1])
    if found and (number := positive_bigint(found[1].lstrip("0"))) is not None:
        return f"CF-{number}"
    return None


def ledger_ticket(value: str | None) -> str | None:
    """Older ledgers included arbitrary tracker keys. Only native ids can enter lookups."""
    if value is not None and value.startswith("CF-") and positive_bigint(value[3:]) is not None:
        return value
    return None

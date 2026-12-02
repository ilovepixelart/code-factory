"""Resolve the board's default retention period for an explicitly requested prune."""

from datetime import datetime, timedelta

from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import BadRequestError
from code_factory.settings.repository import BoardSettingsRepository


async def prune_cutoff(uow: UnitOfWork, now: datetime, days: int | None) -> datetime:
    """Use the caller's period or the configured board period, refusing an unknown cutoff."""
    if days is None:
        async with uow() as session:
            days = (await BoardSettingsRepository(session).read()).prune_days
        if days is None:
            msg = "supply a retention period or configure prune_days"
            raise BadRequestError(msg)
    if type(days) is not int or days < 0:
        msg = "retention days must be a nonnegative whole number"
        raise BadRequestError(msg)
    try:
        return now - timedelta(days=days)
    except OverflowError as error:
        msg = "retention period exceeds the calendar range"
        raise BadRequestError(msg) from error

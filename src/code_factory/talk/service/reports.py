"""Time-based reads exposed by the talk service."""

from datetime import datetime

from code_factory.platform.db import UnitOfWork
from code_factory.talk.models import QuestionWait
from code_factory.talk.repository import TalkRepository
from code_factory.talk.rules import ticket_id, ticket_number


class Reports:
    """Aggregate question timing and input timestamps."""

    _uow: UnitOfWork

    async def question_wait(self, since: datetime, until: datetime) -> QuestionWait:
        """Wait from asking to the owner's first recorded answer."""
        async with self._uow() as session:
            return await TalkRepository(session).question_wait(since, until)

    async def latest_inputs(self, tickets: list[str]) -> dict[str, datetime]:
        """Latest post or answer on each ticket with input."""
        numbers = [ticket_number(ticket) for ticket in tickets]
        async with self._uow() as session:
            inputs = await TalkRepository(session).latest_inputs(numbers)
        return {ticket_id(number): at for number, at in inputs.items()}

    async def owner_inputs(
        self, tickets: list[str], since: datetime, until: datetime
    ) -> dict[str, list[datetime]]:
        """When owners supplied input, without returning their words."""
        numbers = [ticket_number(ticket) for ticket in tickets]
        async with self._uow() as session:
            return await TalkRepository(session).owner_inputs(numbers, since, until)

"""A ticket's history: append-only records, read in the order they were written."""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import BadRequestError
from code_factory.tickets.models import (
    Activity,
    ActivityEntry,
    ActivityMarks,
    ActivityPage,
    NewActivity,
    NoteKind,
)
from code_factory.tickets.repository import TicketRepository
from code_factory.tickets.repository.records import has_record, unanswered_latest
from code_factory.tickets.rules import (
    MAX_NUMBER,
    check_kind,
    check_note,
    describe,
    lookup_numbers,
    ticket_id,
    ticket_number,
)
from code_factory.tickets.service.common import not_found, utc_now
from code_factory.tickets.tables import TicketActivityRow

PAGE_DEFAULT = 25
PAGE_MAX = 100
_ALL = 1_000_000


def to_activity(row: TicketActivityRow) -> Activity:
    """A record's answer."""
    return Activity(
        id=row.id,
        ticket_id=ticket_id(row.ticket_number),
        at=row.at,
        kind=row.kind,
        by=row.by,
        data=row.data,
    )


def _cursor(text: str | None) -> int | None:
    if text is None or not text.isdecimal():
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    return value if value <= MAX_NUMBER else None


def _heads(heads: Mapping[str, str]) -> dict[int, str]:
    return {
        number: head
        for ticket, head in heads.items()
        if (number := ticket_number(ticket)) <= MAX_NUMBER
    }


def _entry(row: TicketActivityRow) -> ActivityEntry:
    return ActivityEntry(
        at=row.at,
        kind=row.kind,
        by=row.by,
        sentence=describe(row.kind, row.data),
        data=row.data,
        id=row.id,
    )


class ActivityService:
    """Append to and read a ticket's history."""

    def __init__(self, uow: UnitOfWork, clock: Callable[[], datetime] = utc_now) -> None:
        self._uow = uow
        self._clock = clock

    async def append(self, ticket: str, record: NewActivity, *, by: str) -> Activity:
        """Append one record to the ticket's history; `record.at` defaults to now."""
        number = ticket_number(ticket)
        kind = check_kind(record.kind)
        async with self._uow() as session:
            tickets = TicketRepository(session)
            if await tickets.find(number) is None:
                raise not_found(number)
            at = record.at or self._clock()
            row = await tickets.append_activity(number, (at, kind, by), record.data)
            return to_activity(row)

    async def append_counted(self, ticket: str, record: NewActivity, *, by: str) -> int:
        """Append one record and return the ticket's new count for its kind."""
        number, kind = ticket_number(ticket), check_kind(record.kind)
        async with self._uow() as session:
            tickets = TicketRepository(session)
            if await tickets.find(number, for_update=True) is None:
                raise not_found(number)
            await tickets.append_activity(
                number, (record.at or self._clock(), kind, by), record.data
            )
            return await tickets.count_kind(number, kind)

    async def list_activity(
        self,
        ticket: str,
        *,
        kinds: list[str] | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        newest_first: bool = False,
    ) -> ActivityPage:
        """The ticket's records, oldest first unless `newest_first`.

        At most `limit` (25 by default, 100 at most); `next_cursor` continues after the last one.
        """
        number = ticket_number(ticket)
        size = min(max(limit or PAGE_DEFAULT, 1), PAGE_MAX)
        async with self._uow() as session:
            tickets = TicketRepository(session)
            if await tickets.find(number) is None:
                raise not_found(number)
            rows = await tickets.activity_of(
                number, kinds, (size + 1, _cursor(cursor), newest_first)
            )
        items = [to_activity(row) for row in rows[:size]]
        more = len(rows) > size
        return ActivityPage(items=items, next_cursor=str(items[-1].id) if more else None)

    async def record_note(
        self, ticket: str, text: str, kind: NoteKind, *, by: str, review_role: str = ""
    ) -> Activity:
        """A note (or a diagnosis) on the ticket's history under the actor's name."""
        note = check_note(text)
        data = {"text": note}
        if kind == "note" and review_role:
            data["review_role"] = review_role
        return await self.append(ticket, NewActivity(kind=kind, data=data), by=by)

    async def count_authored(self, by: str, kind: str) -> int:
        """How many records of `kind` the actor wrote on every ticket; `created` counts tickets."""
        async with self._uow() as session:
            return await TicketRepository(session).count_activity(by, kind)

    async def incomplete_heads(self, heads: Mapping[str, str]) -> set[str]:
        """Identify exact ticket heads that still need a completed Build."""
        numbers = _heads(heads)
        if not numbers:
            return set()
        async with self._uow() as session:
            matched = await TicketRepository(session).incomplete_heads(numbers)
        return {ticket_id(number) for number in matched}

    async def unanswered_latest(
        self, tickets: Sequence[str], kind: str, answers: Sequence[str], field: str
    ) -> dict[str, Activity]:
        """The latest record per requested ticket when its field has no recorded answer."""
        numbers = lookup_numbers(tickets)
        if not numbers:
            return {}
        async with self._uow() as session:
            rows = await unanswered_latest(session, numbers, kind, answers, field)
        return {ticket_id(row.ticket_number): to_activity(row) for row in rows}

    async def has_record(
        self, repository: str, ticket: str, kinds: Sequence[str], data: dict[str, Any]
    ) -> bool:
        """Whether a matching activity exists anywhere in this repository ticket's history."""
        number = ticket_number(ticket)
        if number > MAX_NUMBER:
            return False
        async with self._uow() as session:
            return await has_record(session, repository, number, kinds, data)

    async def entries(self, ticket: str) -> list[ActivityEntry]:
        """Every record of the ticket as a feed entry, oldest first, to merge with other feeds."""
        number = ticket_number(ticket)
        async with self._uow() as session:
            tickets = TicketRepository(session)
            if await tickets.find(number) is None:
                raise not_found(number)
            rows = await tickets.activity_of(number, None, (_ALL, None, False))
        return [_entry(row) for row in rows]

    async def timeline_entries(
        self,
        ticket: str,
        kinds: list[str] | None,
        limit: int,
        after: tuple[datetime, int | None] | None,
        *,
        newest_first: bool,
    ) -> list[ActivityEntry]:
        """The requested history window. A missing tie ID skips the cursor's entire moment."""
        number = ticket_number(ticket)
        async with self._uow() as session:
            tickets = TicketRepository(session)
            if await tickets.find(number) is None:
                raise not_found(number)
            rows = await tickets.timeline_rows(
                number, kinds, limit, after, newest_first=newest_first
            )
        return [_entry(row) for row in rows]

    async def feed_entries(self, ticket: str, limit: int) -> list[ActivityEntry]:
        """Up to `limit` visible entries, with their run finishes for folding."""
        number = ticket_number(ticket)
        if number > MAX_NUMBER:
            return []
        async with self._uow() as session:
            rows = await TicketRepository(session).feed_of(number, limit)
        return [_entry(row) for row in rows]

    async def recovery_entries(
        self, since: datetime, until: datetime
    ) -> dict[str, list[ActivityEntry]]:
        """Board-linked retry starts and evidence by ticket in chronological order."""
        async with self._uow() as session:
            rows = await TicketRepository(session).recovery_activity(since, until)
        found: dict[str, list[ActivityEntry]] = {}
        for row in rows:
            found.setdefault(ticket_id(row.ticket_number), []).append(_entry(row))
        return found

    async def selected_entries(
        self, tickets: Sequence[str], *, kinds: frozenset[str], newest: int
    ) -> dict[str, list[ActivityEntry]]:
        """The requested kinds and recent entries for tickets the caller has read."""
        numbers = lookup_numbers(tickets)
        if not numbers:
            return {}
        async with self._uow() as session:
            rows = await TicketRepository(session).selected_activity(numbers, kinds, newest)
        found: dict[str, list[ActivityEntry]] = {}
        for row in rows:
            found.setdefault(ticket_id(row.ticket_number), []).append(_entry(row))
        return found

    async def evidence_entries(self, ticket: str, head: str = "") -> list[ActivityEntry]:
        """Stage and evidence records for a ticket that has already been read."""
        number = ticket_number(ticket)
        if number > MAX_NUMBER:
            return []
        async with self._uow() as session:
            rows = await TicketRepository(session).evidence_of(number, head)
        return [_entry(row) for row in rows]

    async def records_of(self, tickets: list[str], kind: str) -> dict[str, list[Activity]]:
        """Each ticket's records of `kind`, oldest first, in one read.

        A ticket with none, or an id that names no ticket, is absent from the answer.
        """
        numbers = lookup_numbers(tickets)
        if not numbers:
            return {}
        async with self._uow() as session:
            rows = await TicketRepository(session).kind_of_many(numbers, kind)
        found: dict[str, list[Activity]] = {}
        for row in rows:
            found.setdefault(ticket_id(row.ticket_number), []).append(to_activity(row))
        return found

    async def recent_repository_records(
        self, repository: str, tickets: Sequence[str], kind: str, *, limit: int
    ) -> dict[str, list[Activity]]:
        """The latest matching records per supplied ticket; unrecognised references are absent."""
        numbers: dict[str, int] = {}
        for ticket in tickets:
            try:
                number = ticket_number(ticket)
            except BadRequestError:
                continue
            if number <= MAX_NUMBER:
                numbers[ticket] = number
        if not numbers:
            return {}
        async with self._uow() as session:
            rows = await TicketRepository(session).recent_repository_records(
                repository, sorted(set(numbers.values())), kind, limit
            )
        found: dict[int, list[Activity]] = {}
        for row in rows:
            found.setdefault(row.ticket_number, []).append(to_activity(row))
        return {ticket: found[number] for ticket, number in numbers.items() if number in found}

    async def timed_checks(
        self, newest: int | None, *, repository: str | None = None
    ) -> list[Activity]:
        """The newest visible check activity with step results in the optional repository."""
        async with self._uow() as session:
            rows = await TicketRepository(session).timed_checks(newest, repository=repository)
        return [to_activity(row) for row in rows]

    async def latest_gate_check(self, ticket: str, head: str) -> Activity | None:
        """The most recent attempt eligible to supply this commit's delivery verdict."""
        number = ticket_number(ticket)
        if number > MAX_NUMBER:
            return None
        async with self._uow() as session:
            row = await TicketRepository(session).latest_gate_check(number, head)
            return to_activity(row) if row is not None else None

    async def latest_checks(
        self, heads: Mapping[str, str], excluded_codes: frozenset[int]
    ) -> dict[str, Activity]:
        """One matching check per ticket, with an empty head matching any commit."""
        numbers = _heads(heads)
        if not numbers:
            return {}
        async with self._uow() as session:
            rows = await TicketRepository(session).latest_checks(numbers, excluded_codes)
        return {ticket_id(row.ticket_number): to_activity(row) for row in rows}

    async def latest_marks(self, tickets: list[str]) -> dict[str, ActivityMarks]:
        """When each ticket last moved, was archived and was touched, in one read.

        A ticket with no record is absent from the answer.
        """
        numbers = lookup_numbers(tickets)
        if not numbers:
            return {}
        async with self._uow() as session:
            newest, last = await TicketRepository(session).latest_marks(numbers)
        marks = {number: ActivityMarks(last_at=at) for number, at in last}
        for row in newest:
            if row.kind == "stage":
                marks[row.ticket_number].moved_to = str(row.data.get("to", ""))
                marks[row.ticket_number].moved_at = row.at
            else:
                marks[row.ticket_number].archived_at = row.at
        return {ticket_id(number): mark for number, mark in marks.items()}

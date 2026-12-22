"""What other modules ask of the ticket service: references, lookups, flow facts, scratch."""

import builtins
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from itertools import batched

from code_factory.platform.db import UnitOfWork
from code_factory.platform.errors import BadRequestError
from code_factory.tickets.models import (
    Activity,
    Column,
    Diagnosis,
    DocHit,
    DocumentName,
    IntakeLink,
    NewActivity,
    NoteKind,
    StageMove,
    Ticket,
    TicketAddress,
    TicketCandidate,
    TicketCore,
    TicketFields,
    TicketFlow,
    TicketRef,
    TicketSource,
)
from code_factory.tickets.repository import TicketRepository
from code_factory.tickets.repository.flow import FlowRow
from code_factory.tickets.repository.intake import IntakeLinks
from code_factory.tickets.rules import lookup_numbers, ticket_id, ticket_number
from code_factory.tickets.service.activity import ActivityService
from code_factory.tickets.service.common import to_ticket, utc_now
from code_factory.tickets.service.fieldwrite import read_ticket
from code_factory.tickets.service.unit import TicketUnit

FLOW_BATCH = 2048


async def _flow_batch(
    tickets: TicketRepository,
    rows: tuple[FlowRow, ...],
    stages: Sequence[Column] | None,
    related: dict[str, set[int]],
) -> list[tuple[str, TicketFlow]]:
    numbers = [row.number for row in rows]
    links = await tickets.links_of(numbers)
    moves: dict[int, list[StageMove]] = {n: [] for n in numbers}
    columns = {column.value for column in Column}
    for record in await tickets.moves_of(numbers):
        if record.data.get("to") in columns:
            moves[record.ticket_number].append(
                StageMove(at=record.at, to=Column(record.data["to"]))
            )
    found = []
    for row in rows:
        causes = links[row.number].get("caused_by", [])
        if stages is not None and row.stage not in stages:
            wanted = related.get(row.repository)
            if wanted is None or (row.number not in wanted and wanted.isdisjoint(causes)):
                continue
        fact = TicketFlow(
            id=ticket_id(row.number),
            title=row.title,
            stage=row.stage,
            archived=row.archived,
            branch=row.branch,
            created_at=row.created_at,
            caused_by=[ticket_id(number) for number in causes],
            moves=moves[row.number],
        )
        found.append((row.repository, fact))
    return found


def to_ref(ticket: Ticket) -> TicketRef:
    """A ticket's reference."""
    return TicketRef(
        id=ticket.id,
        repository=ticket.repository,
        title=ticket.title,
        column=ticket.column,
        labels=ticket.labels,
        rank=ticket.rank,
        branch=ticket.branch,
    )


def _intake_fields(current: TicketCore, kind: str, target: str) -> TicketFields | None:
    if kind == "parent":
        return None if current.parent else TicketFields(parent=target)
    if target in current.blocked_by:
        return None
    return TicketFields(blocked_by=[*current.blocked_by, target])


class TicketLookups:
    """Reads and small writes the other modules call on the ticket service."""

    def __init__(self, uow: UnitOfWork, clock: Callable[[], datetime] = utc_now) -> None:
        self._uow = uow
        self._clock = clock

    @asynccontextmanager
    async def unit(
        self, repositories: builtins.list[str], *, wait: float
    ) -> AsyncGenerator[TicketUnit]:
        """One transaction that holds a lock on each named repository, taken in name order.

        A lock not got within `wait` seconds is `UnavailableError`. The transaction commits when
        the block ends and is rolled back when it raises.
        """
        async with self._uow() as session:
            tickets = TicketRepository(session)
            await tickets.lock_repositories(repositories, wait)
            yield TicketUnit(tickets, self._clock)

    async def get_core(self, address: TicketAddress) -> TicketCore | None:
        """The live ticket the address names, or `None`."""
        async with self._uow() as session:
            tickets = TicketRepository(session)
            number = ticket_number(address.id)
            row = await tickets.find(number)
            if row is None or row.repository != address.repository:
                return None
            ticket = await read_ticket(tickets, row)
            return TicketCore(**ticket.model_dump(), trashed=False)

    async def delivery_candidates(self) -> builtins.list[TicketCandidate]:
        """The branched tickets eligible for delivery, in board order."""
        async with self._uow() as session:
            return await TicketRepository(session).delivery_candidates()

    async def list_repositories(self) -> builtins.list[str]:
        """The repositories that hold a ticket on the board, by name."""
        async with self._uow() as session:
            return await TicketRepository(session).repositories()

    async def list_diagnoses(self) -> builtins.list[Diagnosis]:
        """Every diagnosis posted on a ticket, newest first."""
        async with self._uow() as session:
            rows = await TicketRepository(session).diagnoses()
        return [
            Diagnosis(
                ticket_id=ticket_id(row.ticket_number),
                author=row.by,
                text=str(row.data.get("text", "")),
                at=row.at,
            )
            for row in rows
        ]

    async def intake_source_id(self, repository: str, source: str) -> str | None:
        """The durable id for this non-empty source, including a trashed ticket."""
        if not source:
            return None
        async with self._uow() as session:
            number = await TicketRepository(session).intake_source_number(repository, source)
        return ticket_id(number) if number is not None else None

    async def remember_intake_links(self, repository: str, edges: Sequence[IntakeLink]) -> None:
        """Store tracker links before any ticket sourced from the batch can start."""
        sources = {edge.source for edge in edges if edge.kind == "blocked_by"}
        async with self._uow() as session:
            if sources:
                await TicketRepository(session).lock_repositories([repository], 2)
            intake = IntakeLinks(session)
            await intake.remember(repository, edges)
            if sources:
                await intake.record_waits(repository, sources, self._clock())

    async def unresolved_intake_blockers(self, ids: Sequence[str]) -> dict[str, list[str]]:
        """The imported tickets waiting on tracker links that have yet to be written."""
        if not ids:
            return {}
        async with self._uow() as session:
            numbers = lookup_numbers(ids)
            blocked = await IntakeLinks(session).blockers(numbers)
        return {ticket_id(number): targets for number, targets in blocked.items()}

    @staticmethod
    async def _apply_intake_link(
        unit: TicketUnit, address: TicketAddress, kind: str, target: str
    ) -> None:
        if current := await unit.get(address):
            fields = _intake_fields(current, kind, target)
            if fields is not None:
                try:
                    changed = await unit.save_fields(address, fields)
                except BadRequestError:
                    # Invalid local relations, such as a parent cycle, do not retry.
                    changed = []
                if changed:
                    await unit.record(address, "edited", {"fields": changed}, by="intake")

    async def reconcile_intake_links(self, repository: str) -> None:
        """Add newly resolved links without replacing an owner's parent or blockers.

        Settling an edge and writing its local link share the transaction, so a restart or a
        repeated listing cannot reopen a completed edge or restore links the owner later removed.
        """
        async with self._uow() as session:
            tickets = TicketRepository(session)
            await tickets.lock_repositories([repository], 2)
            unit = TicketUnit(tickets, self._clock)
            intake = IntakeLinks(session)
            completed: dict[int, str] = {}
            for edge, child, target, merged in await intake.ready(repository):
                address = TicketAddress(repository=repository, id=ticket_id(child))
                await self._apply_intake_link(unit, address, edge.kind, ticket_id(target))
                edge.settled = True
                if merged and edge.kind == "blocked_by":
                    completed[target] = edge.target
            if completed:
                await tickets.flush()
                for number, source in completed.items():
                    await intake.record_releases(repository, number, source, self._clock())

    async def find_by_source(self, repository: str, source: str) -> Ticket | None:
        """The ticket of `repository` filed from `source`, or `None`."""
        async with self._uow() as session:
            tickets = TicketRepository(session)
            row = await tickets.find_by_source(repository, source)
            if row is None:
                return None
            links = await tickets.links_of([row.number])
            pulls = await tickets.pull_requests_of([row.number])
            return to_ticket(row, links[row.number], pulls.get(row.number))

    async def filed_sources(self, repositories: Sequence[str], prefix: str) -> list[TicketSource]:
        """Visible non-archived tickets filed under a source prefix, in board order."""
        async with self._uow() as session:
            return await TicketRepository(session).filed_sources(repositories, prefix)

    async def existing_sources(self, repository: str) -> frozenset[str]:
        """The sources the repository's tickets were filed from."""
        async with self._uow() as session:
            return frozenset(await TicketRepository(session).sources_of(repository))

    async def branch_ids(self, repository: str, branches: list[str]) -> dict[str, str]:
        """Look up recorded Git branches without interpreting external tracker keys."""
        async with self._uow() as session:
            numbers = await TicketRepository(session).branch_numbers(repository, branches)
        return {branch: ticket_id(number) for branch, number in numbers.items()}

    async def find_by_branch(self, repository: str, branch: str) -> Ticket | None:
        """The ticket of `repository` that holds `branch`, or `None`."""
        async with self._uow() as session:
            tickets = TicketRepository(session)
            row = await tickets.find_by_branch(repository, branch)
            if row is None:
                return None
            links = await tickets.links_of([row.number])
            pulls = await tickets.pull_requests_of([row.number])
            return to_ticket(row, links[row.number], pulls.get(row.number))

    async def merged(self, repository: str, ids: builtins.list[str]) -> frozenset[str]:
        """The ids among `ids`, tickets of `repository`, whose work is merged."""
        numbers = lookup_numbers(ids)
        if not numbers:
            return frozenset()
        async with self._uow() as session:
            found = await TicketRepository(session).merged_among(repository, numbers)
        return frozenset(ticket_id(n) for n in found)

    async def reference_fields(self, ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        """Map ticket IDs to the repository and title shown in lists."""
        numbers = lookup_numbers(ids)
        if not numbers:
            return {}
        async with self._uow() as session:
            rows = await TicketRepository(session).reference_fields(numbers)
        return {ticket_id(number): (repository, title) for number, repository, title in rows}

    async def titles(self, ids: builtins.list[str]) -> dict[str, str]:
        """Titles of the named visible tickets in one read."""
        if not ids:
            return {}
        async with self._uow() as session:
            found = await TicketRepository(session).titles(lookup_numbers(ids))
        return {ticket_id(number): title for number, title in found.items()}

    async def open_titles(self, repository: str) -> builtins.list[tuple[str, str]]:
        """`(id, title)` of each ticket of the repository neither archived nor merged."""
        async with self._uow() as session:
            rows = await TicketRepository(session).open_titles(repository)
        return [(ticket_id(number), title) for number, title in rows]

    async def search_documents(
        self, repository: str, words: builtins.list[str], limit: int
    ) -> builtins.list[DocHit]:
        """Up to `limit` documents of the repository's tickets holding every word, any case."""
        async with self._uow() as session:
            rows = await TicketRepository(session).search_documents(repository, words, limit)
        return [
            DocHit(ticket_id=ticket_id(r.ticket_number), name=DocumentName(r.name), text=r.body)
            for r in rows
        ]

    async def flow_facts(
        self,
        repository: str,
        ids: builtins.list[str] | None = None,
        stages: builtins.list[Column] | None = None,
    ) -> builtins.list[TicketFlow]:
        """What the flow measures read of the repository's tickets, archived ones included.

        `ids` and `stages` narrow the answer; a move is a `stage` record, oldest first.
        """
        found = await self.flow_by_repository([repository], ids=ids, stages=stages)
        return found[repository]

    async def flow_by_repository(
        self,
        repositories: Sequence[str],
        *,
        ids: Sequence[str] | None = None,
        stages: Sequence[Column] | None = None,
        related: Mapping[str, Sequence[str]] | None = None,
    ) -> dict[str, builtins.list[TicketFlow]]:
        """Read the selected stages plus merged tickets and their fixes in each repository."""
        found: dict[str, builtins.list[TicketFlow]] = {name: [] for name in repositories}
        if not found:
            return found
        wanted = None if ids is None else lookup_numbers(ids)
        include = {
            name: set(lookup_numbers(keys))
            for name, keys in (related or {}).items()
            if name in found
        }
        targets = [number for numbers in include.values() for number in numbers]
        async with self._uow() as session:
            tickets = TicketRepository(session)
            rows = await tickets.flow_rows(repositories, wanted, stages, targets)
            for batch in batched(rows, FLOW_BATCH, strict=False):
                for name, ticket in await _flow_batch(tickets, batch, stages, include):
                    found[name].append(ticket)
        return found

    async def record_activity(
        self,
        ticket: str,
        kind: str,
        data: dict[str, object],
        *,
        by: str,
        at: datetime | None = None,
    ) -> Activity:
        """Append a record of `kind` to the ticket's history."""
        record = NewActivity(kind=kind, data=data, at=at)
        return await ActivityService(self._uow, self._clock).append(ticket, record, by=by)

    async def record_note(self, ticket: str, text: str, kind: NoteKind, *, by: str) -> Activity:
        """A note, or a diagnosis, on the ticket's history under the actor's name."""
        return await ActivityService(self._uow, self._clock).record_note(ticket, text, kind, by=by)

    async def count_authored(self, by: str, kind: str) -> int:
        """How many records of `kind` the actor wrote on every ticket."""
        return await ActivityService(self._uow, self._clock).count_authored(by, kind)

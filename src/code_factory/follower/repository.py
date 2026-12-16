"""Queries over the follower's table. Every method runs in the session it is given."""

from collections.abc import Mapping
from datetime import datetime
from itertools import batched

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from code_factory.follower.models import Planned
from code_factory.follower.tables import PresenceRow, QueuePlanRow
from code_factory.platform.db import lock_key
from code_factory.platform.db.unit_of_work import connection_lost
from code_factory.platform.errors import DatabaseUnavailableError

PREFIX = "CF-"
# Each upsert row uses six bind parameters. Leave room below the driver's limit.
PLAN_BATCH = 1000
# Database-wide advisory locks need both the schema and the installation name.
LOCK_KEY = "hashtextextended(current_schema() || :leader_name, 0)"


def _number(ticket_id: str) -> int:
    return int(ticket_id.removeprefix(PREFIX))


class QueueRepository:
    """The queue plan."""

    def __init__(self, session: AsyncSession, factory_id: str = "") -> None:
        self._session = session
        self._factory_id = factory_id

    async def try_pass(self, key: str) -> bool:
        """Do not hold a pool slot waiting for a peer whose pass needs its own pool."""
        return bool(
            await self._session.scalar(select(func.pg_try_advisory_xact_lock(lock_key(key))))
        )

    async def decisions(self, *, timestamp: bool = False) -> dict[str, Planned]:
        """The last scheduler decision for each queued ticket."""
        rows = await self._session.execute(
            select(
                QueuePlanRow.ticket_number,
                QueuePlanRow.note,
                QueuePlanRow.requires_owner,
                QueuePlanRow.waiting_for_capacity,
                QueuePlanRow.planned_at,
            ).where(QueuePlanRow.factory_id == self._factory_id)
        )
        decisions = {}
        for number, note, owner, capacity, at in rows:
            ticket = f"{PREFIX}{number}"
            decisions[ticket] = Planned(
                id=ticket,
                reason=note,
                requires_owner=owner,
                waiting_for_capacity=capacity,
                planned_at=at.isoformat() if timestamp else "",
            )
        return decisions

    async def owner_notes(self) -> dict[str, str]:
        """Only queue decisions requiring owner action."""
        rows = await self._session.execute(
            select(QueuePlanRow.ticket_number, QueuePlanRow.note).where(
                QueuePlanRow.factory_id == self._factory_id, QueuePlanRow.requires_owner
            )
        )
        return {f"{PREFIX}{number}": note for number, note in rows}

    async def replace(self, decisions: Mapping[str, Planned], now: datetime) -> None:
        """Keep only current decisions, leaving unchanged rows untouched."""
        held = await self.decisions()
        gone = (_number(ticket) for ticket in held if ticket not in decisions)
        for numbers in batched(gone, PLAN_BATCH, strict=False):
            await self._session.execute(
                delete(QueuePlanRow).where(
                    QueuePlanRow.factory_id == self._factory_id,
                    QueuePlanRow.ticket_number.in_(numbers),
                )
            )
        changed = (
            {
                "factory_id": self._factory_id,
                "ticket_number": _number(ticket),
                "note": decision.reason,
                "planned_at": now,
                "requires_owner": decision.requires_owner,
                "waiting_for_capacity": decision.waiting_for_capacity,
            }
            for ticket, decision in decisions.items()
            if held.get(ticket) != decision
        )
        for values in batched(changed, PLAN_BATCH, strict=False):
            statement = pg_insert(QueuePlanRow).values(values)
            await self._session.execute(
                statement.on_conflict_do_update(
                    index_elements=[QueuePlanRow.ticket_number, QueuePlanRow.factory_id],
                    set_={
                        "note": statement.excluded.note,
                        "requires_owner": statement.excluded.requires_owner,
                        "waiting_for_capacity": statement.excluded.waiting_for_capacity,
                        "planned_at": statement.excluded.planned_at,
                    },
                )
            )


class Leader:
    """A Postgres session advisory lock held on one connection for the leader's life."""

    def __init__(self, engine: AsyncEngine, factory_id: str = "") -> None:
        self._engine = engine
        self._name = "/code-factory-follower-leader" + (f"/{factory_id}" if factory_id else "")
        self._connection: AsyncConnection | None = None

    async def lead(self) -> bool:
        """Whether this process leads now; takes the lock when it is free."""
        try:
            return await self._lead()
        except Exception as error:
            if not isinstance(error, PoolTimeout) and not connection_lost(error):
                raise
            raise DatabaseUnavailableError("the follower could not reach its database") from error

    async def _lead(self) -> bool:
        connection, self._connection = self._connection, None
        if connection is not None and connection.invalidated:
            await connection.close()
            connection = None
        if connection is None or connection.closed:
            connection = await self._engine.connect()
            statement = f"SELECT pg_try_advisory_lock({LOCK_KEY})"
        else:
            statement = "SELECT 1"
        try:
            took = await connection.scalar(text(statement), {"leader_name": self._name})
            await connection.commit()
        except BaseException:
            try:
                await connection.invalidate()
            finally:
                await connection.close()
            raise
        if took:
            self._connection = connection
            return True
        await connection.close()
        return False

    async def let_go(self) -> None:
        """Free the lock, then give the connection back.

        A closed connection goes back to the pool still holding a session lock, so the lock is
        released first; a connection that cannot release it is dropped from the pool instead.
        """
        connection, self._connection = self._connection, None
        if connection is None:
            return
        try:
            await connection.scalar(
                text(f"SELECT pg_advisory_unlock({LOCK_KEY})"), {"leader_name": self._name}
            )
            await connection.commit()
        except SQLAlchemyError:
            await connection.invalidate()
        await connection.close()


class PresenceRepository:
    """Use the database clock for heartbeats so laptop clocks need not agree."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def publish(self, factory_id: str, report: str) -> None:
        """Replace the previous report without retaining a history of machine details."""
        statement = pg_insert(PresenceRow).values(
            factory_id=factory_id, beat_at=func.now(), report=report
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=["factory_id"], set_={"beat_at": func.now(), "report": report}
            )
        )

    async def reports(self) -> list[tuple[str, datetime, float, str]]:
        """Current capability reports, including disconnected machines."""
        row = PresenceRow
        query = select(
            row.factory_id, row.beat_at, func.extract("epoch", func.now() - row.beat_at), row.report
        ).order_by(row.factory_id)
        return [
            (name, at, float(age), data)
            for name, at, age, data in await self._session.execute(query)
        ]

"""First registration wins. Only a matching request can complete a pending lock."""

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.checks.tables import CheckBlueprintRow, CheckSpecLockRow


class SpecStore:
    """Pin fingerprints without storing verifier instructions or private test paths."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def registered(self, ticket: str) -> bool:
        """Whether an owner pinned a spec for this ticket."""
        return await self._session.get(CheckSpecLockRow, ticket) is not None

    async def pin(self, ticket: str, request: str, receipt: str) -> tuple[str, str] | None:
        """Read the current policy, registering supplied evidence atomically if absent."""
        row = CheckSpecLockRow
        if request or receipt:
            await self._session.execute(
                insert(row)
                .values(ticket=ticket, request_digest=request, receipt_digest=receipt)
                .on_conflict_do_nothing()
            )
        if receipt:
            await self._session.execute(
                update(row)
                .where(
                    row.ticket == ticket, row.request_digest == request, row.receipt_digest == ""
                )
                .values(receipt_digest=receipt)
            )
        saved = await self._session.get(row, ticket)
        return (saved.request_digest, saved.receipt_digest) if saved else None

    async def blueprint(self, ticket: str, revision: str = "", reason: str = "") -> str:
        """A conflicting registration cannot replace a previously chosen workflow."""
        if revision:
            await self._session.execute(
                insert(CheckBlueprintRow)
                .values(ticket=ticket, revision=revision, reason=reason)
                .on_conflict_do_nothing()
            )
        saved = await self._session.get(CheckBlueprintRow, ticket)
        return saved.revision if saved else ""

    async def local_only(self, tickets: list[str]) -> set[str]:
        """A generic remote result cannot prove the owner regression cases."""
        field = CheckBlueprintRow.ticket
        return set(await self._session.scalars(select(field).where(field.in_(tickets))))

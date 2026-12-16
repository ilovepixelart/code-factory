"""Serialize ticket archival with work admission across Factory processes."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.platform.errors import ConflictError
from code_factory.platform.text.numbers import MAX_BIGINT

ARCHIVED = "This ticket is archived. Restore it before starting work."


async def admit_work(session: AsyncSession, number: int) -> None:
    """Hold a shared lock through admission. Archived evaluation scratch tickets run privately."""
    inactive = await session.scalar(
        text(
            "SELECT trashed OR (archived AND NOT scratch) FROM tickets "
            "WHERE number = :number FOR SHARE"
        ),
        {"number": number},
    )
    if inactive:
        raise ConflictError(ARCHIVED)


async def admit_subject(session: AsyncSession, subject: str) -> None:
    """Check ticket-scoped work, leaving main and coordinator work alone."""
    digits = subject.removeprefix("CF-")
    if (
        subject.startswith("CF-")
        and digits.isascii()
        and digits.isdigit()
        and len(digits) <= len(str(MAX_BIGINT))
    ):
        number = int(digits)
        if number <= MAX_BIGINT:
            await admit_work(session, number)


async def suspend_work(session: AsyncSession, number: int, repository: str) -> None:
    """Close transient work in the same transaction as the locked ticket's archive."""
    args = {"number": number, "repo": repository, "ticket": f"CF-{number}"}
    if await session.scalar(
        text("SELECT 1 FROM runs WHERE ticket_id = :number AND exit_code IS NULL LIMIT 1"),
        args,
    ):
        raise ConflictError("an agent is running on this ticket; stop it first")
    await session.execute(
        text(
            "UPDATE permission_requests SET status='expired' WHERE repository=:repo "
            "AND ticket_key=:ticket AND status='pending'"
        ),
        args,
    )
    await session.execute(
        text("DELETE FROM team_leases WHERE ticket_number=:number"),
        args,
    )
    await session.execute(
        text(
            "UPDATE check_runs SET state='lost' WHERE repository=:repo "
            "AND subject=:ticket AND state='queued'"
        ),
        args,
    )
    await session.execute(
        text("DELETE FROM follower_queue_plan WHERE ticket_number=:number"),
        args,
    )

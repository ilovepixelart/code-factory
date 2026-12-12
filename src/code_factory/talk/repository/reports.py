"""Read-only aggregates and timestamps for talk analytics."""

from collections.abc import Sequence
from datetime import datetime
from itertools import batched

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.talk.models import QuestionWait
from code_factory.talk.rules import ticket_id
from code_factory.talk.tables import AnswerRow, PostRow, QuestionRow


class TalkReports:
    """Time-based reads without message bodies."""

    _session: AsyncSession

    async def question_wait(self, since: datetime, until: datetime) -> QuestionWait:
        """Count first answers and report the median time since the question was asked."""
        duration = extract("epoch", QuestionRow.answered_at - QuestionRow.created_at)
        result = await self._session.execute(
            select(func.count(), func.percentile_cont(0.5).within_group(duration)).where(
                QuestionRow.answered_at >= since,
                QuestionRow.answered_at < until,
                QuestionRow.answered_at >= QuestionRow.created_at,
            )
        )
        total, median = result.one()
        return QuestionWait(answered=total, median_seconds=median)

    async def owner_inputs(
        self, numbers: Sequence[int], since: datetime, until: datetime
    ) -> dict[str, list[datetime]]:
        """Only explicit owner comments, messages and answers."""
        found: dict[str, list[datetime]] = {}
        for batch in batched(numbers, 1000, strict=False):
            posts = select(PostRow.ticket_number, PostRow.created_at).where(
                PostRow.ticket_number.in_(batch),
                PostRow.created_at >= since,
                PostRow.created_at < until,
                (PostRow.author == "owner") | PostRow.author.startswith("owner:"),
            )
            answers = (
                select(QuestionRow.ticket_number, AnswerRow.created_at)
                .join(AnswerRow, AnswerRow.question_id == QuestionRow.id)
                .where(
                    QuestionRow.ticket_number.in_(batch),
                    AnswerRow.created_at >= since,
                    AnswerRow.created_at < until,
                    (AnswerRow.by == "owner") | AnswerRow.by.startswith("owner:"),
                )
            )
            for number, at in await self._session.execute(
                posts.union_all(answers).order_by("created_at")
            ):
                found.setdefault(ticket_id(number), []).append(at)
        return found

"""Bounded reads of the current answer across revisions."""

from sqlalchemy import event

from code_factory.talk.models import Reply
from code_factory.talk.service import TalkService
from code_factory.talk.tables import AnswerRow
from code_factory.tickets.models import Ticket
from talk_values import OWNER, RUN


async def test_listing_current_answers_loads_one_revision_per_answered_question(
    talk: TalkService, ticket: Ticket
) -> None:
    for prompt in ("Colour?", "Size?"):
        asked = await talk.ask(ticket.id, prompt, [], by=RUN)
        for answer in ("first", "second", "current"):
            await talk.answer(
                asked.question_id, Reply(text=answer), replace=True, by=OWNER, channel="http"
            )
    loaded: list[str] = []

    def record(row: AnswerRow, _context: object) -> None:
        loaded.append(row.text)

    event.listen(AnswerRow, "load", record)
    try:
        questions = await talk.list_for_ticket(ticket.id)
    finally:
        event.remove(AnswerRow, "load", record)
    assert [q.answer.text for q in questions if q.answer] == ["current", "current"]
    assert loaded == ["current", "current"]

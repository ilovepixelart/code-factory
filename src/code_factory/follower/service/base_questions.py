"""Resolve factual requests for the current PR base left by a settled conflict repair."""

import logging
from pathlib import Path

from code_factory.delivery.service import DeliveryService
from code_factory.git.service import GitService
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.services import Services
from code_factory.runs.service import RunService
from code_factory.stages.service import StageService
from code_factory.talk.models import Question, QuestionFilter
from code_factory.talk.service import TalkService
from code_factory.tickets.service import TicketService

logger = logging.getLogger(__name__)


def requests_current_base(question: Question) -> bool:
    """Recognize the single recommended factual choice, never infer a new target branch."""
    return (
        bool(question.run_id)
        and not question.document
        and not question.several
        and [c.text.casefold() for c in question.choices if c.recommended]
        == ["provide current base"]
    )


async def _resolve(services: Services, question: Question) -> None:
    ticket = await services.get(TicketService).get(question.ticket_id)
    if ticket.archived or ticket.merged:
        return
    ledger = await services.get(StageService).ledger(ticket.id)
    if not ledger.rounds:
        return
    last = ledger.rounds[-1]
    if last.reason != "conflict" or last.run_id != question.run_id:
        return
    run = await services.get(RunService).get(last.run_id)
    if run.ticket_key != ticket.id or run.settled_at is None or not (commits := run.commits or []):
        return
    head = commits[-1]
    git = services.get(GitService)
    tree = Path(run.worktree)
    if await git.head_of(tree) != head:
        return
    branch = await services.get(DeliveryService).conflict_base(ticket.id, head)
    base = await git.prepare_repair_base(ticket.repository, tree.name, branch)
    if await git.head_of(tree) == head:
        await services.get(TalkService).withdraw(
            question.id,
            by="factory",
            evidence=f"Prepared PR base {branch} at {base} for head {head}.",
        )


async def resolve_base_questions(services: Services) -> None:
    """Check only pending PR base requests, independently of other scheduler work."""
    talk = services.get(TalkService)
    cursor = None
    while True:
        page = await talk.list(QuestionFilter(topic="PR base"), cursor=cursor, limit=100)
        for question in page.items:
            if requests_current_base(question):
                try:
                    await _resolve(services, question)
                except CodeFactoryError as error:
                    logger.info("Question %s still pending: %s", question.id, error)
        cursor = page.next_cursor
        if cursor is None:
            return

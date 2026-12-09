"""The demo's scorer answers and the pull request linked to one of its failures."""

from collections.abc import Mapping
from datetime import datetime

from code_factory.evals.models import AnswerRow
from code_factory.evals.service import JudgeService, LinkedImprovements
from code_factory.sample.models.demo import (
    DEMO_ANSWERS,
    DEMO_IMPROVEMENT,
    DEMO_SCORER,
    DEMO_SESSIONS,
    DEMO_TICKETS,
)
from code_factory.sample.rules import pull_url


def _repository(title: str) -> str:
    return next(t.repository for t in DEMO_TICKETS if t.title == title)


async def record_scores(
    judge: JudgeService, improvements: LinkedImprovements, ids: Mapping[str, str], at: datetime
) -> None:
    """Record each scorer answer, then link the failure an improvement answered to its pull.

    Called once the pull requests are recorded: a link names a pull the board already holds.
    """
    stored: dict[str, int] = {}
    for session_id, answer, evidence in DEMO_ANSWERS:
        session = next(s for s in DEMO_SESSIONS if s.session_id == session_id)
        row = AnswerRow.model_validate(
            {
                "session_id": session_id,
                "scorer": DEMO_SCORER[0],
                "answer": answer,
                "evidence": evidence,
                "at": at,
            }
        )
        stored[session_id] = await judge.record_answer(_repository(session.ticket), row)
    failed, answered = DEMO_IMPROVEMENT
    repository = _repository(answered)
    await improvements.link(repository, stored[failed], pull_url(repository, ids[answered]))

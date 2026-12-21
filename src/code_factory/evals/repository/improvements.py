"""Link recorded scorer failures to Delivery history and read their current outcomes."""

from urllib.parse import urlsplit

from sqlalchemy import DateTime, Text, column, func, select, table, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.evals.models.improvements import LinkedFailure
from code_factory.evals.tables import ImprovementLinkRow, JudgementRow
from code_factory.factory.models import ImprovementPage, ImprovementPR, PullState
from code_factory.platform.errors import BadRequestError
from code_factory.platform.text import masked

# Delivery history and its ticket title, projected by the improvement_pull_facts database view.
_PULL = table(
    "improvement_pull_facts",
    column("url", Text),
    column("repository", Text),
    column("opened_at", DateTime(timezone=True)),
    column("state", Text),
    column("title", Text),
)


class ImprovementRepository:
    """Transactional adapter for the scorer evidence and delivery history on this board."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def link(self, repository: str, failure_id: int, url: str) -> None:
        """Accept a negative scorer judgement and a known PR from the same repository."""
        failure = (
            select(JudgementRow.id)
            .where(
                JudgementRow.id == failure_id,
                JudgementRow.repository == repository,
                JudgementRow.kind == "answer",
                JudgementRow.answer == "no",
            )
            .with_for_update(read=True)
        )
        pull = (
            select(_PULL.c.url)
            .where(_PULL.c.url == url, _PULL.c.repository == repository)
            .with_for_update(read=True)
        )
        if await self._session.scalar(failure) is None or await self._session.scalar(pull) is None:
            msg = "the repository must contain the scorer failure and the recorded PR"
            raise BadRequestError(msg)
        await self._session.execute(
            insert(ImprovementLinkRow)
            .values(failure_id=failure_id, pull_url=url)
            .on_conflict_do_nothing()
        )

    async def failures(self, url: str) -> list[LinkedFailure]:
        """Newest 50 confirmed failures for this exact pull in its own repository."""
        j = JudgementRow
        links = ImprovementLinkRow
        query = (
            select(j.repository, j.scorer, j.session_id, j.at, j.evidence)
            .join(links, links.failure_id == j.id)
            .join(_PULL, _PULL.c.url == links.pull_url)
            .where(
                links.pull_url == url,
                j.repository == _PULL.c.repository,
                j.kind == "answer",
                j.answer == "no",
            )
            .order_by(j.at.desc(), j.id.desc())
            .limit(50)
        )
        return [
            LinkedFailure(
                repository=repository,
                scorer=scorer or "",
                session_id=session_id,
                at=at,
                evidence=masked(evidence)[:300],
            )
            for repository, scorer, session_id, at, evidence in (
                await self._session.execute(query)
            ).all()
        ]

    async def page(self, limit: int, cursor: str | None = None) -> ImprovementPage:
        """Continue after the cursor in descending opening time and URL order."""
        pull = _PULL.c
        links = ImprovementLinkRow
        query = (
            select(pull.url, pull.opened_at, pull.state, pull.title, func.count(links.failure_id))
            .join(links, links.pull_url == pull.url)
            .group_by(pull.url, pull.opened_at, pull.state, pull.title)
            .order_by(pull.opened_at.desc(), pull.url.desc())
            .limit(limit + 1)
        )
        if cursor is not None:
            boundary = select(pull.opened_at, pull.url).where(pull.url == cursor).scalar_subquery()
            query = query.where(tuple_(pull.opened_at, pull.url) < boundary)
        rows = (await self._session.execute(query)).all()
        items = []
        for url, opened, state, title, count in rows[:limit]:
            number = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
            items.append(
                ImprovementPR(
                    url=url,
                    number=int(number) if number.isdecimal() else 0,
                    opened_at=opened.timestamp(),
                    state=PullState(state or "open"),
                    title=title,
                    failures=count,
                )
            )
        return ImprovementPage(
            available=True, items=items, next_cursor=items[-1].url if len(rows) > limit else None
        )

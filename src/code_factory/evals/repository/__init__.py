"""Queries over the evals tables. Every method runs in the session it is given."""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import NamedTuple

from sqlalchemy import func, select, tuple_, union_all, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.evals.models import (
    Answer,
    AnswerRow,
    BenchmarkMetadata,
    BenchmarkPage,
    Counts,
    EvalRecord,
    EvalSummary,
    Kind,
    Role,
    Setup,
    StartedBy,
    TaskRun,
)
from code_factory.evals.tables import EvalRecordRow, EvalTaskRunRow, JudgeDayRow, JudgementRow
from code_factory.platform.errors import ConflictError

STALE_CLAIM = timedelta(hours=2)


class AnswerTotals(NamedTuple):
    """A reporting window and its recent subset, counted in one snapshot."""

    total: Counts
    recent: Counts


def _summary(row: EvalRecordRow) -> EvalSummary:
    return EvalSummary(
        id=row.id,
        repository=row.repository,
        set_name=row.set_name,
        kind=Kind(row.kind),
        recorded_at=row.recorded_at,
        setup=Setup(
            stage=row.stage,
            runtime=row.runtime,
            model=row.model,
            instructions=row.instructions,
            memory=row.memory,
            lesson=row.lesson,
            agent=row.agent,
            connection=row.connection,
        ),
        runs=row.runs,
        pass_at_1=row.pass_at_1,
        pass_k=row.pass_k,
        pass_at_k=row.pass_at_k,
        caught=row.caught,
        false_findings=row.false_findings,
        failed=row.failed,
        cost=row.cost,
        tokens=row.tokens,
        receipt=row.receipt,
        benchmark=BenchmarkMetadata.model_validate(row.benchmark)
        if row.benchmark is not None
        else None,
    )


def _record(row: EvalRecordRow, runs: list[EvalTaskRunRow]) -> EvalRecord:
    return EvalRecord(
        **_summary(row).model_dump(),
        task_runs=tuple(
            TaskRun(
                task_id=r.task_id,
                run_no=r.run_no,
                role=Role(r.role),
                passed=r.passed,
                blocking=r.blocking,
            )
            for r in runs
        ),
    )


class EvalRepository:
    """Records, judgements and judge-day claims."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_record(self, record: EvalRecord) -> int:
        """Store a suite run with its tasks, or return the id of the same receipt."""
        values = record.model_dump(exclude={"id", "setup", "task_runs"}) | record.setup.model_dump()
        table = EvalRecordRow
        insert = pg_insert(table).values(**values)
        if record.receipt is not None:
            insert = insert.on_conflict_do_nothing(
                index_elements=[table.repository, table.receipt],
                index_where=table.receipt.is_not(None),
            )
        record_id = await self._session.scalar(insert.returning(table.id))
        if record_id is None:
            return await self._same_receipt(record)
        for run in record.task_runs:
            self._session.add(EvalTaskRunRow(record_id=record_id, **run.model_dump()))
        await self._session.flush()
        return record_id

    async def _same_receipt(self, record: EvalRecord) -> int:
        table = EvalRecordRow
        stored = (
            await self._session.scalars(
                select(table).where(
                    table.repository == record.repository, table.receipt == record.receipt
                )
            )
        ).one()
        runs = list(
            await self._session.scalars(
                select(EvalTaskRunRow)
                .where(EvalTaskRunRow.record_id == stored.id)
                .order_by(EvalTaskRunRow.task_id, EvalTaskRunRow.run_no)
            )
        )
        tasks = tuple(sorted(record.task_runs, key=lambda result: (result.task_id, result.run_no)))
        if _record(stored, runs) != record.model_copy(update={"id": stored.id, "task_runs": tasks}):
            msg = f"evaluation receipt {record.receipt!r} already identifies a different result"
            raise ConflictError(msg)
        return stored.id

    async def benchmark(self, record_id: int) -> EvalRecord | None:
        """Load evidence for one completed benchmark."""
        row = await self._session.get(EvalRecordRow, record_id)
        if row is None or row.benchmark is None:
            return None
        runs = await self._session.scalars(
            select(EvalTaskRunRow)
            .where(EvalTaskRunRow.record_id == record_id)
            .order_by(EvalTaskRunRow.task_id, EvalTaskRunRow.run_no)
        )
        return _record(row, list(runs))

    async def benchmarks(
        self, since: datetime, until: datetime, limit: int, cursor: int | None
    ) -> BenchmarkPage:
        """Read completed benchmarks using the indexed completion time and ID."""
        table = EvalRecordRow
        query = select(table).where(
            table.benchmark.is_not(None), table.recorded_at >= since, table.recorded_at < until
        )
        if cursor is not None:
            boundary = (
                select(table.recorded_at, table.id).where(table.id == cursor).scalar_subquery()
            )
            query = query.where(tuple_(table.recorded_at, table.id) < boundary)
        query = query.order_by(table.recorded_at.desc(), table.id.desc()).limit(limit + 1)
        rows = (await self._session.scalars(query)).all()
        return BenchmarkPage(
            items=[_summary(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    async def measurement_spend(self, since: datetime, until: datetime) -> float | None:
        """Sum measured evaluations and judgements in the window, unknown without a known cost."""
        suite, judge = EvalRecordRow, JudgementRow
        rows = union_all(
            select(suite.cost).where(
                suite.recorded_at >= since,
                suite.recorded_at < until,
                suite.cost.is_not(None),
                suite.cost < float("inf"),
            ),
            select(judge.cost).where(
                judge.at >= since,
                judge.at < until,
                judge.cost.is_not(None),
                judge.cost < float("inf"),
            ),
        ).subquery()
        spent = await self._session.scalar(select(func.sum(rows.c.cost)))
        return float(spent) if spent is not None else None

    async def records(self, repository: str, set_name: str) -> list[EvalRecord]:
        """The set's records, oldest first, each with its task runs."""
        rows = list(
            await self._session.scalars(
                select(EvalRecordRow)
                .where(EvalRecordRow.repository == repository, EvalRecordRow.set_name == set_name)
                .order_by(EvalRecordRow.recorded_at, EvalRecordRow.id)
            )
        )
        runs = await self._session.scalars(
            select(EvalTaskRunRow)
            .where(EvalTaskRunRow.record_id.in_([r.id for r in rows]))
            .order_by(EvalTaskRunRow.task_id, EvalTaskRunRow.run_no)
        )
        by_record: dict[int, list[EvalTaskRunRow]] = {}
        for run in runs:
            by_record.setdefault(run.record_id, []).append(run)
        return [_record(row, by_record.get(row.id, [])) for row in rows]

    async def add_answer(  # one row's columns
        self, repository: str, row: AnswerRow, *, log: str, cost: float | None, by: StartedBy
    ) -> int:
        """Store a scorer's answer about a session; the id it is stored under."""
        stored = JudgementRow(
            repository=repository,
            session_id=row.session_id,
            kind="answer",
            at=row.at,
            scorer=row.scorer,
            answer=row.answer.value,
            evidence=row.evidence,
            log=log,
            cost=cost,
            started_by=by.value,
        )
        self._session.add(stored)
        await self._session.flush()
        return stored.id

    async def add_score(  # noqa: PLR0913  # one row's columns
        self,
        repository: str,
        session_id: str,
        score: int,
        findings: list[str],
        at: datetime,
        *,
        log: str,
        cost: float | None,
        by: StartedBy,
    ) -> None:
        """Store the judge's score of a session."""
        self._session.add(
            JudgementRow(
                repository=repository,
                session_id=session_id,
                kind="score",
                at=at,
                score=score,
                findings=findings,
                log=log,
                cost=cost,
                started_by=by.value,
            )
        )
        await self._session.flush()

    async def answer_counts(
        self,
        repositories: Sequence[str],
        since: datetime,
        until: datetime,
        *,
        recent_since: datetime | None = None,
    ) -> dict[tuple[str, str], AnswerTotals]:
        """Count answers in [since, until) without loading logs or evidence."""
        row = JudgementRow
        recent = row.at >= (recent_since or since)
        rows = await self._session.execute(
            select(
                row.repository,
                row.scorer,
                func.count().filter(row.answer == Answer.YES),
                func.count().filter(row.answer == Answer.NO),
                func.count().filter(row.answer == Answer.UNCLEAR),
                func.count().filter(recent, row.answer == Answer.YES),
                func.count().filter(recent, row.answer == Answer.NO),
                func.count().filter(recent, row.answer == Answer.UNCLEAR),
            )
            .where(
                row.kind == "answer",
                row.repository.in_(repositories),
                row.at >= since,
                row.at < until,
            )
            .group_by(row.repository, row.scorer)
        )
        return {
            (repo, name): AnswerTotals(
                total=Counts(yes=yes, no=no, unclear=unclear),
                recent=Counts(yes=recent_yes, no=recent_no, unclear=recent_unclear),
            )
            for repo, name, yes, no, unclear, recent_yes, recent_no, recent_unclear in rows
            if name is not None
        }

    async def failed_answers(self, repository: str, now: datetime) -> list[AnswerRow]:
        """Only negative answers can trigger a ticket. Retain their evidence, never the log."""
        row = JudgementRow
        rows = await self._session.execute(
            select(row.session_id, row.scorer, row.evidence, row.at)
            .where(
                row.repository == repository,
                row.kind == "answer",
                row.answer == Answer.NO,
                row.at <= now,
            )
            .order_by(row.at, row.id)
        )
        return [
            AnswerRow(
                session_id=session_id, scorer=scorer, answer=Answer.NO, evidence=evidence, at=at
            )
            for session_id, scorer, evidence, at in rows
            if scorer is not None
        ]

    async def scheduled_spent(self, repository: str, since: datetime, now: datetime) -> float:
        """What scheduled judging of the repository cost since `since`."""
        spent = await self._session.scalar(
            select(func.coalesce(func.sum(JudgementRow.cost), 0.0)).where(
                JudgementRow.repository == repository,
                JudgementRow.started_by == "schedule",
                JudgementRow.at >= since,
                JudgementRow.at <= now,
            )
        )
        return float(spent or 0.0)

    async def claim_day(self, repository: str, day: date, now: datetime) -> bool:
        """Claim the day's scheduled judging; a stale unfinished claim can be taken again."""
        claimed = await self._session.execute(
            pg_insert(JudgeDayRow)
            .values(repository=repository, day=day, claimed_at=now)
            .on_conflict_do_update(
                index_elements=[JudgeDayRow.repository, JudgeDayRow.day],
                set_={"claimed_at": now},
                where=(JudgeDayRow.finished_at.is_(None))
                & (JudgeDayRow.claimed_at < now - STALE_CLAIM),
            )
            .returning(JudgeDayRow.repository)
        )
        return claimed.scalar_one_or_none() is not None

    async def finish_day(self, repository: str, day: date, now: datetime) -> None:
        """Mark the day's judging done."""
        await self._session.execute(
            update(JudgeDayRow)
            .where(JudgeDayRow.repository == repository, JudgeDayRow.day == day)
            .values(finished_at=now)
        )

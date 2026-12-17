"""Filing a ticket and copying one."""

from uuid import uuid4

from code_factory.platform.errors import BadRequestError
from code_factory.ticket_writes.models import CREATE_FIELDS, Record
from code_factory.ticket_writes.rules import (
    one_line,
    plan_create,
    unknown_fields,
    with_question,
)
from code_factory.ticket_writes.service.base import WriteBase, graph_for_fields
from code_factory.tickets.models import LinkGraph, NewTicket, TicketAddress

COPY_FIELDS = ("type", "description", "priority", "assignee", "due", "e2e", "tests")


class Creating(WriteBase):
    """Create and duplicate."""

    async def create(
        self,
        repository: str,
        fields: dict[str, str],
        by: str,
        *,
        ask_duplicates: bool = True,
        source_resolution: tuple[str, str] | None = None,
    ) -> TicketAddress:
        """File a ticket in `repository`; the first refusal wins and nothing is written.

        `ask_duplicates` appends the question about open tickets with a like title to the
        description, when a duplicate question is bound.
        """
        await self._known_repository(repository)
        if fields.get("stage", "").strip() not in {"", "spec"}:
            msg = "a new ticket starts in Spec"
            raise BadRequestError(msg)
        refused = unknown_fields(fields, CREATE_FIELDS) or one_line(fields.items())
        if refused is not None:
            raise BadRequestError(refused)
        await self._branch_gone(repository, fields.get("branch", "").strip(), "")
        asked = await self._asked(repository, fields) if ask_duplicates else fields
        async with self._unit([repository]) as unit:
            graph = await graph_for_fields(unit, repository, asked)
            plan = plan_create(repository, asked, graph, self._ports.git.branch_refusal)
            if isinstance(plan, str):
                raise BadRequestError(plan)
            if source_resolution is not None and (
                plan.ticket.source not in (None, "") or any(source_resolution)
            ):
                previous, action = source_resolution
                ref = await unit.file_tracker(plan.ticket, previous, action, by)
                if action == "restore":
                    return ref
            else:
                ref = await unit.insert(plan.ticket)
            for record in plan.activity:
                await unit.record(ref, record.kind, record.data, by=by)
            if plan.branch:
                await unit.set_branch(ref, plan.branch)
            if plan.archived:
                await unit.set_archived(ref, archived=True)
        return ref

    async def _validate_group(
        self, repositories: list[str], fields: dict[str, str], scopes: dict[str, str]
    ) -> None:
        if len(set(repositories)) != len(repositories):
            raise BadRequestError("Choose each repository only once")
        if scopes.keys() - set(repositories):
            raise BadRequestError("Only selected repositories may have a scope")
        tracked = await self._ports.repositories.registered_names()
        if any(repo not in tracked for repo in repositories):
            raise BadRequestError("Choose tracked repositories only")
        local = ("parent", "blocked_by", "caused_by", "branch", "archived", "stage")
        if any(fields.get(key, "").strip() for key in local):
            raise BadRequestError("Set links, branch and stage separately on each ticket")
        refused = unknown_fields(fields, CREATE_FIELDS) or one_line(fields.items())
        if refused is not None:
            raise BadRequestError(refused)

    async def create_group(
        self,
        repositories: list[str],
        fields: dict[str, str],
        by: str,
        *,
        primary_first: bool,
        scopes: dict[str, str],
    ) -> list[TicketAddress]:
        """File independently runnable tickets under one shared board label, atomically."""
        await self._validate_group(repositories, fields, scopes)
        label = f"group-{uuid4().hex[:12]}"
        graph = LinkGraph(ids=[], parent_of={})
        plans = []
        for repo in repositories:
            scoped = fields.copy()
            if scope := scopes.get(repo, "").strip():
                scoped["description"] = (
                    fields.get("description", "") + "\n\n## Repository scope\n" + scope
                )
            asked = await self._asked(repo, scoped)
            plan = plan_create(repo, asked, graph, self._ports.git.branch_refusal)
            if isinstance(plan, str):
                raise BadRequestError(plan)
            plans.append(plan)
        result = []
        async with self._unit(repositories) as unit:
            for plan in plans:
                labels = [*(plan.ticket.labels or []), label]
                if primary_first and result:
                    labels.append(f"wait-review-{result[0].id}")
                new = plan.ticket.model_copy(update={"labels": labels})
                ref = (
                    await unit.file_tracker(new, "", "", by)
                    if new.source not in (None, "")
                    else await unit.insert(new)
                )
                for record in plan.activity:
                    await unit.record(ref, record.kind, record.data, by=by)
                result.append(ref)
        return result

    async def _asked(self, repository: str, fields: dict[str, str]) -> dict[str, str]:
        title = fields.get("title", "").strip()
        if self._duplicate_question is None or not title:
            return fields
        question = await self._duplicate_question(repository, title)
        if not question:
            return fields
        return {**fields, "description": with_question(fields.get("description", ""), question)}

    async def duplicate(self, ref: TicketAddress, by: str) -> TicketAddress:
        """A copy of the ticket's title and card, filed fresh: no branch, stage, links or budget."""
        original = await self._core(ref)
        copy = NewTicket.model_validate(
            {
                "repository": original.repository,
                "title": f"{original.title} (copy)",
                "labels": original.labels,
                **{name: getattr(original, name) for name in COPY_FIELDS},
            }
        )
        async with self._unit([original.repository]) as unit:
            made = await unit.insert(copy)
            record = Record(kind="created", data={"type": original.type, "from": original.id})
            await unit.record(made, record.kind, record.data, by=by)
        return made

"""Bind repository workflow selection to each ticket and its verified head."""

from code_factory.checks.models import Scope
from code_factory.checks.rules import verdict_for
from code_factory.checks.rules.blueprints import Blueprint, regression_command, select_blueprint
from code_factory.checks.service.concluding import ConcludeMixin
from code_factory.checks.service.config import RunConfig, run_config
from code_factory.platform.errors import ConflictError, NotFoundError
from code_factory.tickets.models import Ticket


class BlueprintMixin(ConcludeMixin):
    """Resolve stage instructions and validate the ticket proof."""

    async def _ticket(self, ticket_id: str) -> Ticket:
        try:
            return await self._deps.tickets.get(ticket_id)
        except NotFoundError:
            raise NotFoundError("no such ticket") from None

    async def _config(self, repository: str) -> RunConfig:
        return run_config(await self._deps.settings.load(await self._root(repository)))

    async def _blueprint(self, ticket: Ticket) -> Blueprint | None:
        config = await self._deps.settings.load(await self._root(ticket.repository))
        entries = [
            (e.profile or "", e.label or "", e.regression or "") for e in config.blueprints or ()
        ]
        command = run_config(config).commands[Scope.REACHED]
        try:
            selected = select_blueprint(ticket.type, ticket.labels, entries, command or "")
        except ValueError as error:
            raise ConflictError(str(error)) from error
        revision = selected.revision if selected else ""
        async with self._db() as store:
            pinned = await store.spec.blueprint(
                ticket.id, revision, selected.reason if selected else ""
            )
        if revision != pinned:
            msg = f"restore the registered blueprint, labels and checks for {ticket.id}"
            raise ConflictError(msg)
        if selected and config.agents and config.agents.sandbox is False:
            msg = "bug-fix blueprint requires sandboxed checks"
            raise ConflictError(msg)
        return selected

    async def blueprint_guidance(self, ticket_id: str, stage: str, head: str) -> str:
        """Pin planning guidance and require exact candidate proof for independent review."""
        if stage not in {"spec", "read", "build", "review", "critique", "qa", "security", "tests"}:
            return ""
        ticket = await self._ticket(ticket_id)
        selected = await self._blueprint(ticket)
        if selected is None:
            if (
                stage not in {"spec", "read", "build"}
                and (await self._config(ticket.repository)).quality
            ) and await self.verdict(ticket.repository, ticket_id, head) != "passed":
                raise ConflictError(f"review requires passing quality checks on {head}")
            return ""
        if stage == "build":
            await self._regression(ticket_id, selected)
        elif (
            stage not in {"spec", "read"}
            and await self.verdict(ticket.repository, ticket_id, head) != "passed"
        ):
            msg = f"bug-fix review requires passing regression checks on {head}"
            raise ConflictError(msg)
        return selected.guidance(stage)

    async def _regression(self, ticket_id: str, selected: Blueprint) -> str:
        request, receipt = await self._owner_spec(ticket_id)
        if request is None:
            msg = f"register an owner expected-failure request for {ticket_id}"
            raise ConflictError(msg)
        try:
            return regression_command(selected, receipt)
        except ValueError as error:
            raise ConflictError(str(error)) from error

    async def verdict(self, repository: str, ticket_id: str, head: str) -> str:
        """`passed`, `failed` or `missing` for `head`, on the tree it names."""
        tree_id = await self._deps.git.tree_id(repository, head)
        item = await self._deps.activity.latest_gate_check(ticket_id, head)
        verdict = verdict_for([item.data] if item is not None else [], head, tree_id)
        if verdict == "passed" and item is not None:
            try:
                selected = await self._blueprint(await self._ticket(ticket_id))
            except ConflictError:
                return "failed"
            if item.data.get("quality", "") != (await self._config(repository)).quality:
                return "missing"
            if selected and (
                item.data.get("blueprint") != selected.revision or item.data.get("commit") != head
            ):
                return "missing"
        if (
            verdict == "passed"
            and (await self._spec_refusal(repository, ticket_id, head)) is not None
        ):
            return "failed"
        return verdict

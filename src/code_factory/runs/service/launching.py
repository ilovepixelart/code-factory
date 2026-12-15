"""The command and environment one run starts with: its prompt, settings, MCP server and sandbox.

A claude run carries its sandbox in `--settings`: commands reach no host and no secret and write
only the worktree and the gate's lock folder; its hooks ask the board before a tool runs, tell it
what was said and record the session. The run's environment is this process's without the
variables a run may not read and the board's own settings, plus its connection's, its MCP token
and the board's address.
"""

import logging
import os
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from code_factory.agents.models import PromptParts
from code_factory.agents.service import AgentService, CommandParts
from code_factory.broker.service import BrokerService
from code_factory.git.service import GitService
from code_factory.platform.config import Settings
from code_factory.platform.errors import CodeFactoryError, NotFoundError, UnavailableError
from code_factory.platform.served import Served
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.adapters.runner.wrapper import RUNS_VARIABLE
from code_factory.runs.ports import Given, HookCommandSource, Launch, LaunchPlan
from code_factory.runs.rules import guidance as project
from code_factory.runs.service.codex import CODEX_CONNECTION, CodexLauncher
from code_factory.runs.service.permissions import PermissionService
from code_factory.runs.service.project_hooks import ProjectHooks, project_hooks
from code_factory.sessions.service import SessionService
from code_factory.settings.service import SettingsService
from code_factory.stages.service import StageService
from code_factory.talk.service import TalkService
from code_factory.tickets.service import ReviewService, TicketService

PENDING_DECISION = (
    "\n\nAn owner decision is pending on this ticket. Check `list_questions` before asking. "
    "An open question already asks the owner. If it covers your blocker, finish independent "
    "work and stop. Do not call `ask_question` for that decision, even with different wording."
)

RUNNER = ("-m", "code_factory.runs.adapters.runner")
MCP_TOKEN_VARIABLE = "CODE_FACTORY_MCP_TOKEN"  # noqa: S105  # a name, not a secret
URL_VARIABLE = "CODE_FACTORY_URL"
# Set, it forces the runtime into the default permission mode whatever the agent names; the
# sandbox's credential rules keep the keys from the agent's commands instead.
SCRUB_VARIABLE = "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"
NONCE_BYTES = 12
DECISION_LIMIT = 1400
# The board's own settings, its database address and password among them, never reach a run.
BOARD_PREFIX = "CODE_FACTORY_"


NOT_SERVED = (
    "a run reaches the board's MCP server and hooks over HTTP, so runs start only on a served "
    "board: run code-factory serve"
)


logger = logging.getLogger(__name__)

# The stages that work out where a change goes, so they are given the code map.
MAPPED_STAGES = ("spec", "build")


class RunLauncher:
    """Builds the `Launch` of a run from the neighbours that own each part."""

    def __init__(self, services: Services, settings: Settings, hooks: HookCommandSource) -> None:
        self._services = services
        self._hooks = hooks
        self._codex = CodexLauncher(services, settings.state_dir)
        home = settings.state_dir
        self._home = str(home)
        self._resolved = str(home.resolve())
        self._resolved_parent = str(home.resolve().parent)

    def launch_refusal(self, given: Given) -> str | None:
        """Why no run of `given` can launch now, `None` when one can; nothing is made to ask."""
        if given.runtime not in {"claude", "codex"}:
            return f"unsupported agent runtime {given.runtime}; choose Claude or Codex in Agents"
        if given.runtime == "codex" and not given.connection:
            return CODEX_CONNECTION
        if not self._services.get(Served).serving:
            return NOT_SERVED
        return None

    async def launch(self, plan: LaunchPlan) -> Launch:
        """The wrapper's command line and the run's environment."""
        given = plan.given
        if (refusal := self.launch_refusal(given)) is not None:
            raise UnavailableError(refusal)
        guidance, imported_hooks = await self._project_inputs(plan)
        prompt = await self._prompt(plan, guidance)
        if given.runtime == "codex":
            return await self._codex.launch(plan, prompt)
        kit = self._services.get(AgentService).kit
        resolved = await self._services.get(AgentService).resolve_agent(given.agent or None)
        command = kit.command_for(
            resolved.setup.template or kit.runtime_template(given.runtime),
            CommandParts(
                prompt=prompt,
                permissions=plan.permissions,
                remaining=plan.remaining,
                settings=await self._run_settings(imported_hooks),
                model=given.model,
                mcp=kit.mcp_http_config(self._mcp_url()),
                local=given.local,
            ),
        )
        argv = (
            sys.executable, *RUNNER, str(plan.exit_file),
            "--timeout-seconds", str(plan.timeout_s), "--", *command,
        )  # fmt: skip
        return Launch(argv=argv, env=await self._env(plan), digest=kit.digest(prompt))

    async def _prompt(self, plan: LaunchPlan, guidance: str) -> str:
        kit = self._services.get(AgentService).kit
        if plan.prompt is not None:
            prompt = plan.prompt
        else:
            ticket = await self._services.get(TicketService).get(plan.ticket.id)
            task = kit.stage_task(
                kit.fill_task(
                    kit.built_in_task(plan.stage), ticket.id, ticket.tests or "", ticket.e2e or ""
                ),
                plan.stage,
                roles=await self._review_notes(ticket.repository) if plan.stage == "review" else "",
            )
            if plan.stage in MAPPED_STAGES:
                task = "\n\n".join(p for p in (task, await self._map(ticket.repository)) if p)
            waiting = await self._services.get(TalkService).pending_messages(ticket.id)
            prompt = kit.build_prompt(
                PromptParts(
                    ticket_id=ticket.id,
                    title=ticket.title,
                    kind=plan.ticket.kind,
                    branch=plan.tree.branch,
                    stage=plan.stage,
                    task=task,
                    nonce=secrets.token_hex(NONCE_BYTES),
                    source=plan.ticket.source,
                    messages=tuple(m.text for m in waiting),
                )
            )
        prompt += guidance
        if plan.stage == "build":
            prompt += await self._review_feedback(plan.ticket.id)
        elif plan.stage == "review":
            prompt += await self._review_criteria(plan.ticket.id)
        decisions = await self._owner_decisions(plan.ticket.id)
        if decisions:
            prompt += decisions
        ticket_id = plan.ticket.id
        if (await self._services.get(TalkService).open_counts([ticket_id]))[ticket_id]:
            prompt += PENDING_DECISION
        return prompt if plan.nudge is None else f"{prompt}\n\n{plan.nudge}"

    async def _project_inputs(self, plan: LaunchPlan) -> tuple[str, ProjectHooks]:
        """Read enabled project inputs from the same committed revision."""
        repository = plan.ticket.repository
        try:
            root = await self._services.get(RepositoryService).get(repository)
        except NotFoundError:
            return "", {}
        config = await self._services.get(SettingsService).load(root)
        agents = config.agents
        paths = agents.project_guidance if agents else None
        claude = plan.given.runtime == "claude"
        edits = claude and agents is not None and agents.project_edit_hooks is True
        commits = claude and agents is not None and agents.project_commit_hooks is True
        if paths == [] and not edits and not commits:
            return "", {}
        commit = await self._services.get(GitService).base_tip(repository)
        if commit is None:
            if paths is None and not edits and not commits:
                return "", {}
            raise UnavailableError("Project guidance needs a committed default branch")
        guidance = await self._project_guidance(plan, paths, commit) if paths != [] else ""
        hooks = (
            await project_hooks(
                self._services, Path(self._home), root, plan, commit, edits=edits, commits=commits
            )
            if edits or commits
            else {}
        )
        return guidance, hooks

    async def _skill_hint(
        self, repository: str, commit: str, path: str, files: set[str]
    ) -> str | None:
        git = self._services.get(GitService)
        policy = path.removesuffix("SKILL.md") + "agents/openai.yaml"
        settings = None
        if policy in files:
            settings = await git.read_file_at(repository, commit, policy)
            if settings is None:
                return None
        content = await git.read_file_at(repository, commit, path)
        return project.description(content, settings) if content is not None else None

    async def _skill_index(self, plan: LaunchPlan, commit: str, files: set[str]) -> str:
        references = []
        task = " ".join((plan.ticket.title, *plan.ticket.labels, plan.stage))
        candidates = project.candidates(files, task)
        remaining = project.INDEX_BYTES
        for path in candidates[: project.MAX_CANDIDATES]:
            hint = await self._skill_hint(plan.ticket.repository, commit, path, files)
            if hint is not None:
                entry = f"- {path}  {hint}".rstrip()
                remaining -= len(entry.encode()) + 1
                if remaining < 0:
                    break
                references.append(entry)
        if remaining < 0 or len(candidates) > project.MAX_CANDIDATES:
            references.append("Partial skill index. Additional skills may exist.")
        return project.prompt(commit, [], references)

    async def _project_guidance(
        self, plan: LaunchPlan, paths: list[str] | None, commit: str
    ) -> str:
        git = self._services.get(GitService)
        repository = plan.ticket.repository
        files = await git.guidance_files(repository, commit)
        if paths is None:
            return await self._skill_index(plan, commit, files)
        sections = []
        references = []
        remaining = project.INLINE_BYTES
        for path in dict.fromkeys(paths):
            if not project.allowed(path):
                raise UnavailableError(f"Invalid project guidance path {path}")
            content = await git.read_file_at(repository, commit, path) if path in files else None
            if content is None:
                raise UnavailableError(f"Missing project guidance at {commit}: {path}")
            section = f"\n\n{path}\n{content}"
            size = len(section.encode())
            if size > remaining:
                references.append(f"- {path}")
            else:
                remaining -= size
                sections.append(section)
        return project.prompt(commit, sections, references)

    async def _review_feedback(self, ticket: str) -> str:
        """Give both runtimes the same open blockers, even on a custom build prompt."""
        findings = await self._services.get(ReviewService).blocking_findings(ticket)
        if not findings:
            return ""
        entries = []
        for finding in findings:
            location = finding.requirement or f"{finding.file}:{finding.line}"
            entries.append(f"{finding.id} [{finding.severity}] {location}: {finding.text}")
        return self._services.get(AgentService).kit.evidence_block(
            f"Open review findings for {ticket}",
            "Check against the current requirements and diff. Read ticket activity with "
            "`list_activity` for the full history, including any omitted findings.",
            entries,
            secrets.token_hex(NONCE_BYTES),
        )

    async def _review_criteria(self, ticket: str) -> str:
        checks = await self._services.get(StageService).requirement_checks(ticket)
        if not checks:
            return ""
        entries = [f"{key}: {', '.join(names) or 'no named check'}" for key, names in checks]
        return self._services.get(AgentService).kit.evidence_block(
            f"Checks named by the requirements of {ticket}",
            "Names alone do not prove a check ran or passed. Read the full requirements "
            "with `read_document` and verify each result against the revision under review.",
            entries,
            secrets.token_hex(NONCE_BYTES),
        )

    async def _owner_decisions(self, ticket: str) -> str:
        """Carry current answers across document, stage, and harness boundaries."""
        talk = self._services.get(TalkService)
        questions = await talk.recent_decisions(ticket)
        line = self._services.get(AgentService).kit.one_line
        entries = []
        for q in questions:
            if q.answer is None:
                continue
            details = [
                c.description for c in q.choices if c.text in q.answer.picked and c.description
            ]
            entries.append(
                f"Question #{q.id} ({line(q.document) or 'ticket'}): {line(q.text)}\n"
                f"Owner selected or wrote: {line(q.answer.text)}"
                + (" | " + line(" / ".join(details)) if details else "")
            )
            if len(entries[-1]) > DECISION_LIMIT:
                entries[-1] = (
                    f"Question #{q.id} ({line(q.document) or 'ticket'}): "
                    f"{line(q.text)[:180]}… "
                    "Read its full answer with list_questions before proceeding."
                )
        if not entries:
            return ""
        return (
            "\n\nOwner decisions for this ticket. Apply each answer wherever the same choice "
            "appears in the requirements, spec, implementation or tests. Prior question and "
            "choice wording describes the decision. If a changed requirement needs a new "
            "choice, quote the prior answer in the new question and explain what changed. "
            "For full answers or earlier decisions use list_questions(status='answered').\n"
            + "\n".join(entries)
        )

    async def _map(self, repository: str) -> str:
        """The repository's code map; empty when its files cannot be listed, which no run needs."""
        try:
            files = await self._services.get(GitService).tracked_files(repository)
        except CodeFactoryError as error:
            logger.warning("runs: no code map of %s: %s", repository, error)
            return ""
        return self._services.get(AgentService).kit.code_map(files)

    async def _review_notes(self, repository: str) -> str:
        """What the repository's config adds to a review: its roles, then its guardrails."""
        kit = self._services.get(AgentService).kit
        try:
            root = await self._services.get(RepositoryService).get(repository)
            agents = (await self._services.get(SettingsService).load(root)).agents
        except CodeFactoryError as error:
            logger.warning("runs: no review roles of %s: %s", repository, error)
            return ""
        if agents is None:
            return ""
        notes = [
            kit.role_notes(list(agents.review_roles or [])),
            kit.guardrail_note(list(agents.sensitive_paths or []), agents.large_change),
        ]
        return "\n\n".join(note for note in notes if note)

    async def _run_settings(self, imported_hooks: ProjectHooks) -> str:
        kit = self._services.get(AgentService).kit
        hooks = self._hooks.run_hooks()
        capture = self._services.get(SessionService).capture_hook()
        rules = await self._services.get(PermissionService).rules()
        settings = kit.with_permission_hook(rules, approval=True, command=hooks.permission)
        settings = kit.with_capture_hooks(settings, capture.command, hooks.recall)
        settings = kit.with_rewrite_guard(kit.with_tell_hook(settings, hooks.tell), hooks.rewrite)
        for event, groups in imported_hooks.items():
            settings["hooks"][event].extend(groups)
        return kit.run_settings(
            state=kit.state_forms(self._home, self._resolved),
            hooks=settings,
            sandbox=True,
            kept=[],
            locks=kit.lock_folders(self._home, self._resolved_parent),
            keys=[],
        )

    def _mcp_url(self) -> str:
        served = self._services.get(Served)
        return f"{served.base_url.rstrip('/')}/mcp/"

    async def _env(self, plan: LaunchPlan) -> dict[str, str]:
        kit = self._services.get(AgentService).kit
        unreadable = set(kit.unreadable_names(os.environb.keys()))
        env = {
            name: value
            for name, value in os.environ.items()
            if os.fsencode(name) not in unreadable and not name.startswith(BOARD_PREFIX)
        }
        env.pop(SCRUB_VARIABLE, None)
        if plan.given.connection:
            connection = await self._services.get(AgentService).run_connection(
                plan.given.connection, plan.given.model, plan.given.runtime
            )
            for name, value in connection.env.items():
                if value is None:
                    env.pop(name, None)
                else:
                    env[name] = value.get_secret_value()
        if plan.given.runtime == "claude" and plan.given.max_tokens is not None:
            issued = await self._services.get(BrokerService).issue_run_token(
                plan.run_id, None, None, datetime.now(UTC) + timedelta(seconds=plan.lifetime_s)
            )
            env.update(
                kit.telemetry_env(
                    endpoint=None,
                    protocol=None,
                    ticket_id=plan.ticket.id,
                    run_id=plan.run_id,
                    stage=plan.stage,
                    repository=plan.ticket.repository,
                    receiver=None,
                    grant=(issued.telemetry_url, issued.token),
                )
            )
        env[MCP_TOKEN_VARIABLE] = plan.token
        env[URL_VARIABLE] = self._services.get(Served).base_url
        env[RUNS_VARIABLE] = str(plan.exit_file.parent)
        return env

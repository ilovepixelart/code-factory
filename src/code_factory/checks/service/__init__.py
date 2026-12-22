"""The checks module's public API: runs, verdicts, main's checks, verification, runner claims."""

import asyncio
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from code_factory.checks.adapters.seed import setup_command
from code_factory.checks.models import ApplySetup, EnvironmentReport, Scope, SetupCheck, SetupReport
from code_factory.checks.rules import discovery, recommendations
from code_factory.checks.service.base import CheckDeps, CheckOptions, utc_now
from code_factory.checks.service.config import run_config
from code_factory.checks.service.environment import inspect_environment, requirements
from code_factory.checks.service.spec import SpecMixin
from code_factory.git.models import HookOutcome
from code_factory.platform.contained import Work
from code_factory.platform.deadlines import setup_time
from code_factory.platform.errors import CodeFactoryError, ConflictError
from code_factory.settings.models import ships

if TYPE_CHECKING:
    from code_factory.settings.models.config import RepositoryConfig


class CheckService(SpecMixin):
    """Runs the repository's checks command, keeps its verdicts and hands checks to runners.

    No transaction is open across a subprocess or a git call: rows are written before and after
    in short units of work. Errors are the platform's classes with the sentences a person reads.
    """

    async def readiness(
        self,
        repository: str,
        settings: RepositoryConfig | None = None,
        tracked: Mapping[str, Path] | None = None,
    ) -> tuple[str | None, EnvironmentReport, str]:
        """Probe tools and fingerprint the same settings the readiness row describes."""
        config = run_config(settings) if settings is not None else await self._config(repository)
        required = requirements(config, None, (), {})
        tools = await inspect_environment(
            repository, self._policy, self._opts.program, required, tracked
        )
        root = tracked[repository] if tracked is not None else await self._root(repository)
        return await self._deps.git.inspection_tip(root), tools, config.main_revision()

    async def setup_report(self, repository: str) -> SetupReport:
        """Inspect the last fetched default branch without running repository code."""
        root = await self._root(repository)
        settings = await self._deps.settings.load(root)
        config = run_config(settings)
        git = self._deps.git
        commit = await git.inspection_tip(root)
        files = await git.regular_file_sizes(repository, commit) if commit is not None else {}
        names = discovery.manifests(files)
        projects = []
        for name in names[: discovery.MAX_PROJECTS]:
            text = None
            if (
                commit is not None
                and files[name] <= discovery.MAX_MANIFEST
                and name.endswith(("package.json", "pyproject.toml"))
            ):
                text = await git.read_file_at(repository, commit, name)
            projects.append(discovery.inspect_project(name, text, files))
        language = discovery.primary_language(files)
        proposal = recommendations.recommend(tuple(projects), files, language)
        can_create = await self._deps.settings.can_create_config(root)
        environment = await inspect_environment(
            repository,
            self._policy,
            self._opts.program,
            requirements(config, proposal if can_create else None, tuple(projects), files),
        )
        latest = None
        if commit is not None and config.commands[Scope.FULL] is not None:
            async with self._db() as store:
                latest = await store.runs.setup_id(repository, commit, config.main_revision())
        return SetupReport(
            latest_check_id=latest,
            ships=ships(settings.agents),
            environment=environment,
            language=language,
            recommendation=proposal,
            can_create=can_create,
            commit=commit,
            projects=tuple(projects),
            omitted=len(names) - len(projects),
            ci=discovery.ci_systems(files),
            skills=discovery.skill_count(files),
            setup=config.setup is not None,
            ticket_check=config.commands[Scope.REACHED] is not None,
            main_check=config.commands[Scope.FULL] is not None,
            containment=config.containment(),
        )

    async def apply_setup(self, repository: str, request: ApplySetup) -> SetupCheck:
        """Recheck the preview, create local settings once and verify the reviewed tip."""
        report = await self.setup_report(repository)
        proposal = report.recommendation
        if (
            not report.can_create
            or report.commit != request.commit
            or proposal is None
            or proposal.config != request.config
        ):
            raise ConflictError("Setup changed. Scan again and review the settings.")
        if report.environment.missing:
            missing = ", ".join(report.environment.missing)
            raise ConflictError(
                f"Missing from the trusted Factory PATH: {missing}. Scan again after installation."
            )
        await self._deps.settings.create_config(await self._root(repository), proposal.config)
        check_id = await self.start_main(repository, request.commit)
        return await self.setup_check(repository, check_id)

    async def format_build(self, repository: str, name: str, branch: str, base: str) -> None:
        """Run the checkout owner's formatter before fetching the completed Build."""
        config = await self._config(repository)
        command = config.formatter
        if command is None:
            return
        await self._policy.refresh()

        async def write(tree: Path) -> None:
            log = self._opts.state_dir / "hooks" / f"{tree.name}.format.log"
            code = await self._runner.run(
                Work.CHECKS,
                repository,
                command,
                tree,
                log,
                float(config.timeout or 120),
                require_sandbox=True,
            )
            if code != 0:
                raise ConflictError(f"Build formatting failed. See {log}")

        await self._deps.git.format_candidate(repository, name, branch, base, write)

    async def worktree_setup(self, repository: str, tree: Path, ticket: str) -> HookOutcome:
        """Set up a freshly made agent clone using the main checkout's config."""
        root = await self._deps.repositories.get(repository)
        setup = run_config(await self._deps.settings.load(root)).setup
        if setup is None:
            return HookOutcome(code=0)
        await self._policy.refresh()
        log = self._opts.state_dir / "hooks" / f"{tree.name}.setup.log"
        await self._setup_event(ticket, "started", setup.limit_s)
        state = "failed"
        try:
            async with setup_command(
                self._opts.state_dir, repository, tree, setup.command, ticket=ticket
            ) as command:
                with setup_time(setup.limit_s):
                    code = await self._runner.run(
                        Work.SETUP, repository, command, tree, log, setup.limit_s
                    )
            if code is None:
                state = "timed_out"
            elif code == 0:
                state = "finished"
            return HookOutcome(code=code, log=log, limit_s=setup.limit_s)
        except asyncio.CancelledError:
            state = "cancelled"
            raise
        finally:
            await self._setup_event(ticket, state, setup.limit_s)

    async def _setup_event(self, ticket: str, state: str, seconds: float) -> None:
        """Expose progress without disclosing the command, environment or output."""
        try:
            await self._deps.tickets.record_activity(
                ticket, f"setup.{state}", {"timeout_seconds": seconds}, by="board"
            )
        except CodeFactoryError:
            logging.getLogger(__name__).warning(
                "Could not record setup for %s", ticket, exc_info=True
            )


__all__ = ["CheckDeps", "CheckOptions", "CheckService", "utc_now"]

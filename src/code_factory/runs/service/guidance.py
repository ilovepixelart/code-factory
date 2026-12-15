"""Resolve a launch's guidance against one immutable Git revision."""

from code_factory.git.service import GitService
from code_factory.platform.errors import UnavailableError
from code_factory.runs.ports import LaunchPlan
from code_factory.runs.rules import guidance as project


class ProjectGuidance:
    """Share discovery, invocation controls and explicit selections across runtimes."""

    def __init__(self, git: GitService) -> None:
        self._git = git

    async def _skill_hint(
        self, repository: str, commit: str, path: str, files: set[str], prefix: str
    ) -> str | None:
        git = self._git
        policy = path.removesuffix("SKILL.md") + "agents/openai.yaml"
        settings = None
        if policy in files:
            settings = await git.read_file_at(repository, commit, policy)
            if settings is None:
                return None
        content = (
            prefix
            if project.complete_header(prefix)
            else await git.read_file_at(repository, commit, path)
        )
        return project.description(content, settings) if content is not None else None

    async def _skill_index(self, plan: LaunchPlan, commit: str, files: set[str]) -> str:
        references = []
        task = " ".join((plan.ticket.title, *plan.ticket.labels, plan.stage))
        prefixes = {}
        if len(files) > 1:
            prefixes = await self._git.skill_prefixes(plan.ticket.repository, commit)
        candidates = project.candidates(files, task, prefixes)
        remaining = project.INDEX_BYTES
        for path in candidates[: project.MAX_CANDIDATES]:
            hint = await self._skill_hint(
                plan.ticket.repository, commit, path, files, prefixes.get(path, "")
            )
            if hint is not None:
                entry = f"- {path}  {hint}".rstrip()
                remaining -= len(entry.encode()) + 1
                if remaining < 0:
                    break
                references.append(entry)
        if remaining < 0 or len(candidates) > project.MAX_CANDIDATES:
            references.append("Partial skill index. Additional skills may exist.")
        return project.prompt(commit, [], references)

    async def resolve(self, plan: LaunchPlan, paths: list[str] | None, commit: str) -> str:
        """Render an explicit selection or discover matching skills for this ticket."""
        git = self._git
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

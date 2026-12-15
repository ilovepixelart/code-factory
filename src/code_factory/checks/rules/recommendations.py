"""Conservative starter settings, scoped to one project and a known test command."""

import re
from pathlib import PurePosixPath

from code_factory.checks.models import ProjectTools, Recommendation

_INSTALL = {
    "package-lock.json": "npm ci",
    "npm-shrinkwrap.json": "npm ci",
    "pnpm-lock.yaml": "pnpm install --frozen-lockfile",
    "bun.lock": "bun install --frozen-lockfile",
    "bun.lockb": "bun install --frozen-lockfile",
    "uv.lock": "uv sync --frozen",
}
_WEB = {"JavaScript", "TypeScript", "Vue", "Svelte"}


def _matches(project: ProjectTools, language: str | None) -> bool:
    if language in _WEB:
        return "Node.js" in project.stack
    return language is not None and language in project.stack


def _commands(project: ProjectTools) -> tuple[str, str] | None:
    commands = project.commands
    if "Node.js" in project.stack:
        tests = [cmd for cmd in commands if cmd.endswith((" run test", " run test:unit"))]
        if not tests:
            return None
        check = f"{project.manager} run check"
        return tests[0], check if check in commands else tests[0]
    if "Python" in project.stack:
        if not any(cmd.endswith("pytest") for cmd in commands):
            return None
        return commands[-1], " && ".join(commands)
    if commands:
        return commands[0], commands[0]
    return None


def _proposal(project: ProjectTools, files: dict[str, int]) -> Recommendation | None:
    path = PurePosixPath(project.manifest)
    commands = _commands(project)
    if not commands or not all(
        re.fullmatch(r"\w[\w.-]*", part, re.ASCII) for part in path.parent.parts
    ):
        return None
    prefix = "" if path.parent == PurePosixPath(".") else f"cd ./{path.parent} && "
    ticket, main = commands
    config = f'[checks]\ncommand = "{prefix}{ticket}"\nmain = "{prefix}{main}"\n'
    setup = None
    reason = f"Detected {ticket} in {path.name}."
    for lock, install in _INSTALL.items():
        if str(path.with_name(lock)) in files and install.split()[0] == project.manager:
            setup = prefix + install
            config += f'\n[agents]\nsetup = "{setup}"\n'
            reason += f" Use {lock} for a reproducible install."
            break
    return Recommendation(
        manifest=project.manifest,
        reason=reason,
        config=config,
        main_command=prefix + main,
        setup_command=setup,
    )


def recommend(
    projects: tuple[ProjectTools, ...], files: dict[str, int], language: str | None
) -> Recommendation | None:
    """Prefer a matching stack, then the nearest project. Leave ambiguous choices to the owner."""
    candidates = [project for project in projects if _commands(project)]
    matches = [project for project in candidates if _matches(project, language)]
    if language is not None and not matches:
        return None
    choices = matches or candidates
    if not choices:
        return None
    depth = min(project.manifest.count("/") for project in choices)
    nearest = [project for project in choices if project.manifest.count("/") == depth]
    return _proposal(nearest[0], files) if len(nearest) == 1 else None

"""Read project structure as data. Only known tools and script names become suggestions."""

import json
import re
import tomllib
from pathlib import PurePosixPath

from code_factory.checks.models import ProjectTools

MAX_PROJECTS = 8
MAX_MANIFEST = 256 * 1024
_MANIFESTS = {"package.json", "pyproject.toml", "Cargo.toml", "go.mod"}
_IGNORED = {"node_modules", "vendor", ".venv", "dist", "build", "static", "third_party"}
_LOCKS = {
    "pnpm-lock.yaml": "pnpm",
    "package-lock.json": "npm",
    "npm-shrinkwrap.json": "npm",
    "yarn.lock": "yarn",
    "bun.lock": "bun",
    "bun.lockb": "bun",
}
_SCRIPTS = ("check", "lint", "type:check", "typecheck", "type-check", "test", "test:unit", "build")
_FRAMEWORKS = {
    "vue": "Vue",
    "react": "React",
    "next": "Next.js",
    "nuxt": "Nuxt",
    "svelte": "Svelte",
    "typescript": "TypeScript",
    "vitest": "Vitest",
    "jest": "Jest",
}
_SKILL = re.compile(r"\.(agents|claude)/skills/[\w-]+/SKILL\.md")


def manifests(files: dict[str, int]) -> list[str]:
    """Root projects first, followed by the nearest nested manifests."""
    found = []
    for path in files:
        name = PurePosixPath(path)
        if name.name in _MANIFESTS and not _IGNORED.intersection(name.parts):
            found.append(path)
    return sorted(found, key=lambda path: (path.count("/"), path))


def skill_count(files: dict[str, int]) -> int:
    """Count candidate files independently of per-ticket selection and manual-only settings."""
    return sum(1 for path in files if _SKILL.fullmatch(path))


def ci_systems(files: dict[str, int]) -> tuple[str, ...]:
    """Report conventional CI files without inferring that a workflow is enabled."""
    found = []
    if any(re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path) for path in files):
        found.append("GitHub Actions")
    if ".gitlab-ci.yml" in files:
        found.append("GitLab CI")
    if {"azure-pipelines.yml", "azure-pipelines.yaml"}.intersection(files):
        found.append("Azure Pipelines")
    return tuple(found)


def _manager(path: PurePosixPath, files: dict[str, int], declared: object) -> tuple[str, str]:
    managers = {tool for lock, tool in _LOCKS.items() if str(path.with_name(lock)) in files}
    if isinstance(declared, str):
        name = declared.partition("@")[0]
        if name not in _LOCKS.values():
            return "", "Unrecognized package manager declaration."
        managers.add(name)
    if len(managers) > 1:
        return "", "Conflicting package manager evidence. Confirm the intended lockfile."
    if not managers:
        return "", "No local lockfile or package manager declaration. Check workspace settings."
    return managers.pop(), ""


def _node(path: PurePosixPath, text: str, files: dict[str, int]) -> ProjectTools:
    package = json.loads(text)
    if not isinstance(package, dict):
        raise TypeError
    manager, warning = _manager(path, files, package.get("packageManager"))
    dependencies = set()
    for key in ("dependencies", "devDependencies"):
        values = package.get(key)
        if isinstance(values, dict):
            dependencies.update(values)
    stack = tuple(label for name, label in _FRAMEWORKS.items() if name in dependencies)
    scripts = package.get("scripts")
    commands = ()
    if manager and isinstance(scripts, dict):
        commands = tuple(
            f"{manager} run {name}"
            for name in _SCRIPTS
            if isinstance(scripts.get(name), str) and scripts[name].strip()
        )
    return ProjectTools(
        manifest=str(path),
        stack=("Node.js", *stack),
        manager=manager,
        declares_packages=bool(dependencies),
        commands=commands,
        warning=warning,
    )


def _python(path: PurePosixPath, text: str, files: dict[str, int]) -> ProjectTools:
    package = tomllib.loads(text)
    tools = package.get("tool", {})
    project = package.get("project", {})
    if not isinstance(tools, dict):
        raise TypeError
    uv = str(path.with_name("uv.lock")) in files
    prefix = "uv run --frozen " if uv else ""
    commands = tuple(
        prefix + cmd
        for key, cmd in (("ruff", "ruff check ."), ("pytest", "pytest"))
        if key in tools
    )
    return ProjectTools(
        manifest=str(path),
        stack=("Python",),
        manager="uv" if uv else "",
        commands=commands,
        declares_packages=isinstance(project, dict) and bool(project.get("dependencies")),
    )


def inspect_project(name: str, text: str | None, files: dict[str, int]) -> ProjectTools:
    """Malformed and oversized manifests stay visible without blocking other projects."""
    path = PurePosixPath(name)
    if path.name == "go.mod":
        return ProjectTools(
            manifest=name, stack=("Go",), commands=("GOCACHE=$PWD/.cache/go-build go test ./...",)
        )
    if path.name == "Cargo.toml":
        return ProjectTools(
            manifest=name, stack=("Rust",), manager="Cargo", commands=("cargo test",)
        )
    if text is not None:
        try:
            if path.name == "package.json":
                return _node(path, text, files)
            return _python(path, text, files)
        except TypeError, ValueError, RecursionError:
            pass
    return ProjectTools(
        manifest=name, stack=(), warning="Manifest unreadable, invalid or over 256 KiB."
    )


_LANGUAGES = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".cs": "C#",
    ".php": "PHP",
    ".rb": "Ruby",
    ".swift": "Swift",
    ".scala": "Scala",
    ".dart": "Dart",
    ".c": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".hpp": "C++",
    ".ex": "Elixir",
}
_GENERATED = _IGNORED | {"coverage", "generated", "__generated__", ".next", "target", "out"}


def primary_language(files: dict[str, int]) -> str | None:
    """Rank recognized source by committed bytes. Avoid breaking ties arbitrarily."""
    totals: dict[str, int] = {}
    for name, size in files.items():
        path = PurePosixPath(name)
        language = _LANGUAGES.get(path.suffix.lower())
        if language is None or not size or _GENERATED.intersection(path.parts):
            continue
        if name.endswith((".min.js", ".d.ts", ".pb.go", "_pb2.py")) or ".generated." in name:
            continue
        totals[language] = totals.get(language, 0) + size
    largest = max(totals.values(), default=0)
    leaders = [name for name, size in totals.items() if size == largest]
    return leaders[0] if len(leaders) == 1 else None

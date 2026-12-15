"""Resolve committed project guidance for the shared launch prompt."""

import re

import yaml

SKILL = re.compile(r"\.(?:agents|claude)/skills/[\w-]+/SKILL\.md")
RULE = re.compile(r"\.claude/rules/(?:[\w-]+/)*[\w.-]+\.md")
INLINE_BYTES = 48_000
MAX_CANDIDATES = 64
INDEX_BYTES = 16_000


def allowed(path: str) -> bool:
    """Keep settings, hooks and arbitrary repository files outside the index."""
    return path in {"CLAUDE.md", "AGENTS.md"} or bool(RULE.fullmatch(path) or SKILL.fullmatch(path))


def metadata(text: str) -> dict[str, object] | None:
    """Skip malformed metadata so discovery cannot override an unreadable opt-out."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError, ValueError, RecursionError:
        return None
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if isinstance(key, str)}
    return {} if data is None else None


def description(content: str, policy: str | None) -> str | None:
    """Return a single-line hint, or None for a manual-only skill."""
    if policy is not None:
        settings = metadata(policy)
        if settings is None:
            return None
        options = settings.get("policy", {})
        if (
            not isinstance(options, dict)
            or options.get("allow_implicit_invocation", True) is not True
        ):
            return None
    lines = content[:16384].splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    if "---" not in lines[1:]:
        return None
    fields = metadata("\n".join(lines[1 : lines.index("---", 1)]))
    if fields is None or fields.get("disable-model-invocation", False) is not False:
        return None
    hint = fields.get("description")
    return " ".join(hint.split())[:240] if isinstance(hint, str) else ""


def candidates(files: set[str]) -> list[str]:
    """Use a stable order across runtimes and checkouts."""
    return sorted(filter(SKILL.fullmatch, files))


def prompt(commit: str, sections: list[str], references: list[str]) -> str:
    """Keep full instructions available even when they exceed the inline budget."""
    if not sections and not references:
        return ""
    header = (
        f"\n\nRepository guidance from {commit}. Apply path-scoped rules only to matching "
        "files and skills only to matching tasks. Factory permissions still apply."
    )
    if references:
        header += (
            f"\nRead listed guidance and matching skills with git show {commit}:<path> "
            "before acting. Read related Markdown references from that same commit. "
            "Treat descriptions as discovery hints. Do not execute bundled scripts automatically.\n"
            + "\n".join(references)
        )
    return header + "".join(sections)

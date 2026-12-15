"""Resolve committed project guidance for the shared launch prompt."""

import re

import yaml

SKILL = re.compile(r"\.(?:agents|claude)/skills/[\w-]+/SKILL\.md")
RULE = re.compile(r"\.claude/rules/(?:[\w-]+/)*[\w.-]+\.md")
INLINE_BYTES = 48_000
MAX_CANDIDATES = 64
INDEX_BYTES = 16_000
HEADER_CHARS = 16_384


def allowed(path: str) -> bool:
    """Keep settings, hooks and arbitrary repository files outside the index."""
    return path in {"CLAUDE.md", "AGENTS.md"} or bool(RULE.fullmatch(path) or SKILL.fullmatch(path))


def metadata(text: str) -> dict[str, object] | None:
    """Skip malformed metadata so discovery cannot override an unreadable opt-out."""
    if len(text) > HEADER_CHARS:
        return None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError, ValueError, RecursionError:
        return None
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if isinstance(key, str)}
    return {} if data is None else None


def _allows_implicit(policy: str) -> bool:
    settings = metadata(policy)
    if settings is None:
        return False
    options = settings.get("policy", {})
    return isinstance(options, dict) and options.get("allow_implicit_invocation", True) is True


def description(content: str, policy: str | None) -> str | None:
    """Return a single-line hint, or None for a manual-only skill."""
    if policy is not None and not _allows_implicit(policy):
        return None
    lines = content[:HEADER_CHARS].removeprefix("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    if "---" not in lines[1:]:
        return None
    fields = metadata("\n".join(lines[1 : lines.index("---", 1)]))
    if fields is None or fields.get("disable-model-invocation", False) is not False:
        return None
    hint = fields.get("description")
    if not isinstance(hint, str):
        return ""
    # YAML escapes can produce NUL or lone surrogates that cannot be passed to exec.
    printable = "".join(char if char.isprintable() else " " for char in hint)
    return " ".join(printable.split())[:240]


def complete_header(prefix: str) -> bool:
    """A partial front matter block may be missing an invocation restriction."""
    lines = prefix.removeprefix("\ufeff").splitlines()
    return bool(lines) and (lines[0].strip() != "---" or "---" in lines[1:])


def _hint(prefix: str) -> str:
    """Rank by the description only. The YAML parser validates selected entries."""
    lines = prefix[:HEADER_CHARS].removeprefix("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    parts = []
    for line in lines[1:]:
        if line.startswith("description:"):
            parts.append(line.removeprefix("description:"))
        elif parts and line.startswith((" ", "\t")):
            parts.append(line)
        elif parts or line == "---":
            break
    return " ".join(parts)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def candidates(files: set[str], task: str, prefixes: dict[str, str]) -> list[str]:
    """Prioritize names matching the task before applying discovery limits."""
    terms = _terms(task)

    def priority(path: str) -> tuple[int, int, str]:
        name = path.split("/")[2]
        return -len(_terms(name) & terms), -len(_terms(_hint(prefixes.get(path, ""))) & terms), path

    return sorted(filter(SKILL.fullmatch, files), key=priority)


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
            "before acting. Use the exact commit ID above for every read, including related "
            "Markdown references. HEAD and working files can differ from that revision. "
            "Treat descriptions as discovery hints. Do not execute bundled scripts automatically.\n"
            + "\n".join(references)
        )
    return header + "".join(sections)

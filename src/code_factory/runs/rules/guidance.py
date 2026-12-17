"""Resolve committed project guidance for the shared launch prompt."""

import re
import unicodedata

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
    """Keep whole identifiers and their camel-case parts for cross-language matching."""
    terms: set[str] = set()
    for match in re.finditer(r"[^\W_]+", unicodedata.normalize("NFKC", text)):
        word = match.group()
        terms.add(word.casefold())
        if word.islower() or word.isupper():
            continue
        start = 0
        for i in range(1, len(word)):
            if word[i].isupper() and (
                word[i - 1].islower() or (word[i - 1].isupper() and word[i + 1 : i + 2].islower())
            ):
                terms.add(word[start:i].casefold())
                start = i
        terms.add(word[start:].casefold())
    return terms


def candidates(
    files: set[str], task: str, prefixes: dict[str, str], *, stage: str = ""
) -> list[str]:
    """Prefer ticket-specific names and descriptions, then stage matches and stable paths."""
    terms = _terms(task)
    stages = _terms(stage)

    def priority(path: str) -> tuple[int, int, int, int, str]:
        name = _terms(path.split("/")[2])
        hint = _terms(_hint(prefixes.get(path, "")))
        return (
            -len(name & terms),
            -len(hint & terms),
            -len(name & stages),
            -len(hint & stages),
            path,
        )

    return sorted(filter(SKILL.fullmatch, files), key=priority)


def skill_index(
    entries: list[tuple[str, str]], *, partial: bool
) -> tuple[list[str], tuple[str, ...]]:
    """Share identical hints without merging skills or dropping their pinned paths."""
    groups: dict[str, list[str]] = {}
    offered = []
    remaining = INDEX_BYTES
    for path, hint in entries:
        # A second path costs the comma and space instead of another bullet and hint.
        extra = len(path.encode()) + 2
        if hint not in groups:
            extra += 1 + (len(hint.encode()) + 2 if hint else 0)
        if extra > remaining:
            partial = True
            continue
        remaining -= extra
        groups.setdefault(hint, []).append(path)
        offered.append(path)
    lines = [f"- {', '.join(paths)}  {hint}".rstrip() for hint, paths in groups.items()]
    if partial:
        lines.append("Partial skill index. Additional skills may exist.")
    return lines, tuple(offered)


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
            "\nBefore acting, read listed guidance and matching skills with "
            f"git show {commit}:<path>. "
            "Use that revision for all reads, including linked Markdown. "
            "Descriptions are hints only. "
            "Never run bundled scripts automatically.\n" + "\n".join(references)
        )
    return header + "".join(sections)

"""Check the test delta and select an inexpensive first pass from the branch's merge base."""

import argparse
import ast
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

SCRIPT_TEST = re.compile(r"""\b(?:test|it|describe)\s*(?:\.\w+\s*)?\(\s*(['"`])([^\n]+?)\1\s*,""")
SCRIPT_SKIP = re.compile(
    r"\b(?:test|it|describe)\s*\.\s*(skip(?:If)?|todo|fails(?:If)?|fixme)\s*\("
)
PY_SKIP = re.compile(r"(?:^|\.)(?:skip|skipIf|skipUnless|skipif|xfail|skipTest)$")
ASSERTION = re.compile(r"^\s*(?:assert\b|expect\s*\(|(?:self\.)?assert[A-Z]\w*\s*\()")
ROOTS = ("src/code_factory/", "tests/", "web/src/")
# The fast pass runs these flows of a changed module; e2e runs only in the full gate and CI.
TIERS = ("unit", "integration")
# Always run the source rules. Select related component tests using Vitest's dependency graph.
WEB_UNIT = ("web/tests/unit/", "web/tests/support/")
WEB_COMPONENT = "web/tests/component/"
INSTRUCTIONS = ("CLAUDE.md", "AGENTS.md")
INSTRUCTION_LINES = 100


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    """Read the repository with external diff drivers and replacement refs disabled."""
    return subprocess.run(  # noqa: S603  # git subcommands are dispatched internally
        ["git", "--no-replace-objects", *args],  # noqa: S607  # uses the caller's git
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=check,
    )


def baseline(requested: str | None) -> str:
    """Resolve the common ancestor without fetching or moving a branch."""
    ref = requested or os.environ.get("CODE_FACTORY_CHECKS_BASE")
    if ref is None:
        remote = git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False)
        ref = remote.stdout.decode().strip() if remote.returncode == 0 else "main"
    tip = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    return git("merge-base", "HEAD", tip.stdout.decode().strip()).stdout.decode().strip()


def paths(base: str) -> list[str]:
    """Both sides of moves, changes against the base, and local untracked input files."""
    diff = git(
        "diff", "--no-ext-diff", "--no-textconv", "--name-only", "--no-renames", "-z", base, "--"
    ).stdout
    new = git(
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        "--exclude=.claude/worktrees/",
        "--exclude=.code-factory/worktrees/",
    ).stdout
    return sorted({p.decode(errors="surrogateescape") for p in (diff + new).split(b"\0") if p})


def test_file(path: str) -> bool:
    """Recognize the Python, Vue unit, and browser test file conventions."""
    name = Path(path).name
    return (name.startswith("test_") and name.endswith(".py")) or name.endswith(
        (".test.ts", ".spec.ts", ".test.js", ".spec.js")
    )


def previous(base: str, path: str) -> str:
    """The old test source, empty for a path newly added."""
    return git("show", f"{base}:{path}", check=False).stdout.decode(errors="replace")


def current(path: str) -> str:
    """The working-copy test source, empty for a removed path."""
    file = Path(path)
    if file.is_file() and not file.is_symlink():
        return file.read_text(encoding="utf-8", errors="replace")
    return ""


def _python_facts(text: str) -> tuple[Counter[str], Counter[str]]:
    tree = ast.parse(text)
    cases: Counter[str] = Counter()
    skips: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                cases[node.name] += 1
            for decorator in node.decorator_list:
                route = decorator.func if isinstance(decorator, ast.Call) else decorator
                if PY_SKIP.search(ast.unparse(route)):
                    skips[ast.unparse(decorator)] += 1
        if isinstance(node, ast.Call) and PY_SKIP.search(ast.unparse(node.func)):
            skips[ast.unparse(node)] += 1
    return cases, skips


def facts(path: str, text: str) -> tuple[Counter[str], Counter[str], int]:
    """Test identities, skip forms, and assertion-like source lines."""
    if path.endswith(".py"):
        cases, skips = _python_facts(text)
    else:
        cases = Counter(match[2] for match in SCRIPT_TEST.finditer(text))
        skips = Counter(match[1] for match in SCRIPT_SKIP.finditer(text))
    return cases, skips, sum(bool(ASSERTION.search(line)) for line in text.splitlines())


def review(base: str, changed: list[str]) -> int:
    """Block deleted tests, new skips, and a net loss of assertion lines.

    Tests, skips and assertions are compared across every changed test file together, so a
    move or split preserves the totals. Individual files with fewer assertions get a warning.
    """
    before: Counter[str] = Counter()
    after: Counter[str] = Counter()
    skips_before: Counter[str] = Counter()
    skips_after: Counter[str] = Counter()
    where: dict[str, str] = {}
    asserted = [0, 0]
    for path in filter(test_file, changed):
        old_text, new_text = previous(base, path), current(path)
        old, no_skips, was = facts(path, old_text)
        new, skipped, now = facts(path, new_text)
        before.update(old)
        after.update(new)
        skips_before.update(no_skips)
        skips_after.update(skipped)
        where.update(dict.fromkeys(skipped, path))
        asserted[0] += was
        asserted[1] += now
        if old_text and new_text and now < was:
            print(f"Warning: {path!r} has fewer assertion lines ({was} to {now}).")
    refused = False
    for marker in sorted(skips_after - skips_before):
        refused = True
        print(
            f"Test delta: {where[marker]!r} adds a new skip or expected failure ({marker[:120]})."
        )
    if asserted[1] < asserted[0]:
        refused = True
        was, now = asserted
        print(f"Test delta: the changed tests have fewer assertion lines ({was} to {now}).")
    if deleted := before - after:
        refused = True
        for name in sorted(deleted):
            print(f"Test delta: test function or case {name!r} was deleted.")
    for path in INSTRUCTIONS:
        count = len(current(path).splitlines())
        if count > INSTRUCTION_LINES:
            print(f"Warning: {path} has {count} lines. Aim for 100 or fewer.")
    return int(refused)


def _module_tests(path: str) -> list[str] | None:
    """The unit and integration folders of a changed module, or the changed test file itself."""
    if path in {"scripts/gate_delta.py", "tests/integration/test_gate_delta.py"}:
        target = "tests/integration/test_gate_delta.py"
        return [target] if Path(target).is_file() and Path(path).is_file() else None
    if path.startswith(ROOTS[0]):
        module, _, rest = path.removeprefix(ROOTS[0]).partition("/")
        targets = [
            f"tests/{tier}/{module}" for tier in TIERS if Path(f"tests/{tier}/{module}").is_dir()
        ]
        if rest and module != "platform" and targets:
            return targets
    if (
        path.startswith(ROOTS[1])
        and "/" in path.removeprefix(ROOTS[1])
        and test_file(path)
        and re.fullmatch(r"[A-Za-z0-9_./-]+", path)
        and Path(path).is_file()
    ):
        return [path]
    return None


def affected(changed: list[str]) -> int:
    """Print safely selectable pytest paths and whether Vue needs its unit suite."""
    python: set[str] = set()
    vue = False
    components = False
    for path in changed:
        if path.endswith(".md") or path in {".gitignore", ".env.example"}:
            continue
        if path.startswith(WEB_UNIT) or (
            path.startswith(ROOTS[2]) and not path.startswith("web/src/generated/")
        ):
            vue = True
            components |= not path.startswith("web/tests/unit/")
        elif path.startswith(WEB_COMPONENT):
            components = True
        elif path.startswith("web/tests/e2e/"):
            continue
        elif (targets := _module_tests(path)) is not None:
            python.update(targets)
        else:
            print("full")
            return 0
    for path in sorted(python):
        if not any(str(parent) in python for parent in Path(path).parents):
            print(f"python {path}")
    if vue:
        print("vue")
    if components:
        print("components")
    return 0


def main() -> int:
    """Run the requested branch comparison."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("review", "affected", "base", "lockfiles"))
    parser.add_argument(
        "--base", help="compare with this ref's merge base (default: origin/HEAD or main)"
    )
    args = parser.parse_args()
    try:
        base = baseline(args.base)
        if args.action == "base":
            print(base)
            return 0
        changed = paths(base)
        if args.action == "lockfiles":
            for path in ("uv.lock", "site/uv.lock", "web/pnpm-lock.yaml"):
                if path in changed:
                    print(path)
            return 0
        return review(base, changed) if args.action == "review" else affected(changed)
    except (OSError, subprocess.CalledProcessError, SyntaxError) as error:
        parser.exit(2, f"Cannot check the branch delta: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())

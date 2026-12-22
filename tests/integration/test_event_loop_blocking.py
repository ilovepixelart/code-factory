"""No blocking call sits directly in an `async def` under `src/`.

The walk is lexical: `anyio.to_thread.run_sync(path.read_text)` passes a reference, not a call,
so wrapped work never appears in the async body; a sync helper that blocks is allowed because only
its async callers are checked. Refactor a finding into a sync helper run on a worker thread rather
than suppressing the test.
"""

import ast
from pathlib import Path
from typing import override

from repo_files import ROOT

_PATHLIB = frozenset({"read_bytes", "write_bytes", "read_text", "write_text", "open"})
_PATH_METADATA = frozenset(
    {
        "chmod",
        "glob",
        "is_dir",
        "is_file",
        "is_symlink",
        "iterdir",
        "lstat",
        "mkdir",
        "readlink",
        "resolve",
        "rglob",
        "rmdir",
        "stat",
        "touch",
        "unlink",
    }
)
_MODULE_ATTRS = {
    "Path": frozenset({"cwd", "home"}),
    "time": frozenset({"sleep"}),
    "subprocess": frozenset({"run", "call", "check_call", "check_output", "Popen"}),
    "os": frozenset({"system", "popen", "waitpid", "stat", "lstat", "scandir", "listdir"}),
    "requests": frozenset({"get", "post", "put", "patch", "delete", "head", "request"}),
    "socket": frozenset({"create_connection", "getaddrinfo", "gethostbyname"}),
    "sqlite3": frozenset({"connect"}),
    "shutil": frozenset({"copy", "copy2", "copytree", "rmtree", "move", "which"}),
}
_NAMES = frozenset({"open", "input"})


def blocking_calls(source: str) -> list[tuple[int, str]]:
    """Blocking calls lexically inside an `async def` of `source`: (line, label)."""
    findings: list[tuple[int, str]] = []
    scope: list[bool] = []  # True while the nearest enclosing function is async
    awaited: set[ast.expr] = set()

    class Finder(ast.NodeVisitor):
        def _scoped(self, node: ast.AST, *, is_async: bool) -> None:
            scope.append(is_async)
            self.generic_visit(node)
            scope.pop()

        @override
        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._scoped(node, is_async=True)

        @override
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._scoped(node, is_async=False)

        @override
        def visit_Lambda(self, node: ast.Lambda) -> None:
            self._scoped(node, is_async=False)

        @override
        def visit_Await(self, node: ast.Await) -> None:
            # Only the outer operation is awaited, never the calls evaluating its arguments.
            awaited.add(node.value)
            self.generic_visit(node)

        @override
        def visit_Call(self, node: ast.Call) -> None:
            if scope and scope[-1]:
                label = _label(node.func)
                if label is None and node not in awaited and isinstance(node.func, ast.Attribute):
                    label = _metadata(node.func)
                if label is not None:
                    findings.append((node.lineno, label))
            self.generic_visit(node)

    Finder().visit(ast.parse(source))
    return findings


def _metadata(func: ast.Attribute) -> str | None:
    # SQLAlchemy has a synchronous query builder called exists() too.
    if func.attr == "exists":
        match func.value:
            case ast.BinOp(op=ast.Div()) | ast.Call(func=ast.Name(id="Path")):
                return ".exists(...)"
    if func.attr in {"read", "readline"} and ast.unparse(func.value) in {
        "sys.stdin",
        "sys.stdin.buffer",
    }:
        return "stdin read"
    if func.attr in _PATH_METADATA:
        return f".{func.attr}(...)"
    return None


def _label(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name) and func.id in _NAMES:
        return f"{func.id}(...)"
    if isinstance(func, ast.Attribute):
        if func.attr in _PATHLIB:
            return f".{func.attr}(...)"
        if isinstance(func.value, ast.Name) and func.attr in _MODULE_ATTRS.get(func.value.id, ()):
            return f"{func.value.id}.{func.attr}(...)"
    return None


def test_the_guard_flags_blocking_calls_and_lets_wrapped_work_through() -> None:
    source = """
import time, subprocess
from pathlib import Path
import anyio

async def bad():
    time.sleep(1)
    subprocess.run(["ls"])
    Path("x").read_text()
    open("f")

async def good(path):
    await anyio.to_thread.run_sync(path.read_text)
    await anyio.sleep(1)

def sync_helper(path):
    time.sleep(1)
    return path.read_text()
"""
    assert blocking_calls(source) == [
        (7, "time.sleep(...)"),
        (8, "subprocess.run(...)"),
        (9, ".read_text(...)"),
        (10, "open(...)"),
    ]


def test_path_checks_are_offloaded_even_when_passed_to_an_awaited_function() -> None:
    assert blocking_calls("""
async def paths(folder, async_folder, query):
    folder.mkdir()
    await save(folder.resolve())
    (folder / "data").exists()
    shutil.which("git")
    await async_folder.mkdir()
    await async_folder.resolve()
    await asyncio.to_thread(folder.stat)
    query.exists()
    Path.cwd()
    Path.home()
    Path("root").exists()
    sys.stdin.read()
    await asyncio.to_thread(sys.stdin.read)
""") == [
        (3, ".mkdir(...)"),
        (4, ".resolve(...)"),
        (5, ".exists(...)"),
        (6, "shutil.which(...)"),
        (11, "Path.cwd(...)"),
        (12, "Path.home(...)"),
        (13, ".exists(...)"),
        (14, "stdin read"),
    ]


def test_no_blocking_call_runs_on_the_event_loop() -> None:
    violations = [
        f"{path.relative_to(ROOT)}:{line} {label}"
        for path in sorted(Path(ROOT / "src").rglob("*.py"))
        for line, label in blocking_calls(path.read_text(encoding="utf-8"))
    ]
    assert not violations, "blocking call in `async def`:\n" + "\n".join(violations)

"""The optional mutation check runs only changed source in a disposable checkout."""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

from git_support import commit, git, make_repo, write

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "gate_mutation.py"
SOURCE = "src/code_factory/demo/rules.py"


@pytest.mark.parametrize(
    ("assertion", "negation", "boundary"),
    [
        ("isinstance(label(8), str)", "survived", "survived"),
        ("label(8) == 'small'", "was caught", "survived"),
        ("label(10) == 'large'", "was caught", "was caught"),
    ],
)
def test_mutation_checks_the_disposable_copy_and_leaves_the_branch_alone(
    tmp_path: Path, assertion: str, negation: str, boundary: str
) -> None:
    repo = make_repo(tmp_path)
    base = """def label(amount):
    return 'old'

def unrelated():
    return True
"""
    write(repo, "src/code_factory/__init__.py", "")
    write(repo, "src/code_factory/demo/__init__.py", "")
    commit(
        repo,
        "Create a module and its test",
        **{
            SOURCE: base,
            "tests/unit/demo/test_rules.py": (
                "from code_factory.demo.rules import label\n"
                f"def test_label():\n    assert {assertion}\n"
            ),
        },
    )
    base_sha = git(repo, "rev-parse", "HEAD")
    changed = base.replace("return 'old'", "return 'small' if amount < 10 else 'large'")
    commit(repo, "Adjust the label boundary", **{SOURCE: changed})

    result = subprocess.run(  # noqa: S603  # run the checked-in helper over a test repository
        [sys.executable, str(SCRIPT), base_sha],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert f"{SOURCE}:2 negation at byte 23 {negation}" in result.stdout
    assert f"{SOURCE}:2 boundary < to <= at byte 30 {boundary}" in result.stdout
    assert f"{SOURCE}:5" not in result.stdout
    assert (repo / SOURCE).read_text() == changed
    assert not git(repo, "status", "--porcelain")


def test_each_boundary_changes_in_isolation_even_after_multibyte_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    gate = importlib.import_module("gate_mutation")
    source = "def inside(π): return 0 < (π) <= 10 and 8 >= π > 3\n"
    original = source.encode()
    variants = {
        change.apply(original).decode()
        for change in gate.mutations(original, {1})
        if change.description.startswith("boundary")
    }
    assert variants == {
        source.replace("0 <", "0 <="),
        source.replace("<= 10", "< 10"),
        source.replace("8 >=", "8 >"),
        source.replace("> 3", ">= 3"),
    }

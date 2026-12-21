"""The promotion helper moves the ticket's first-parent delta onto a divergent test branch."""

import os
import subprocess
from pathlib import Path

from git_support import ENV, commit, git, make_repo

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/promote-ticket.sh"


def test_promotion_retries_after_push_without_including_unrelated_commits(tmp_path: Path) -> None:
    checkout = make_repo(tmp_path)
    git(checkout, "branch", "test")
    commit(checkout, "Unrelated work", unrelated="main only")
    git(checkout, "switch", "-c", "factory/FE-1-menu")
    commit(checkout, "Fix menu", menu="correct")
    git(checkout, "switch", "main")
    git(checkout, "merge", "--no-ff", "--no-edit", "factory/FE-1-menu")
    git(checkout, "push", "origin", "main", "test")
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\ncase "$1 $2" in\n'
        '"repo view") echo team/pilot;;\n'
        '"pr view") case "$*" in *mergeCommit*) echo "$MERGE_SHA";; *) echo MERGED;; esac;;\n'
        '"pr list") ;;\n'
        '"pr create") echo "$*";;\n'
        "*) exit 1;;\nesac\n"
    )
    gh.chmod(0o755)
    env = {
        **ENV,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "MERGE_SHA": git(checkout, "rev-parse", "HEAD"),
    }
    for _ in range(2):
        result = subprocess.run(  # noqa: S603
            ["/bin/sh", str(SCRIPT), "1", "test"],
            env=env,
            cwd=checkout,
            check=True,
            capture_output=True,
            text=True,
        )
        assert "--draft --base test --head promotion/test/pr-1" in result.stdout
    git(checkout, "fetch", "origin", "promotion/test/pr-1")
    assert git(checkout, "ls-tree", "--name-only", "FETCH_HEAD").splitlines() == [
        "menu",
        "readme.md",
    ]


def test_open_ticket_preview_is_opt_in_and_pinned_to_its_delta(tmp_path: Path) -> None:
    checkout = make_repo(tmp_path)
    git(checkout, "branch", "test")
    commit(checkout, "Unrelated work", unrelated="main only")
    git(checkout, "switch", "-c", "factory/FE-1-menu")
    commit(checkout, "Fix menu", menu="correct")
    head = commit(checkout, "Add tests", tests="verified")
    git(checkout, "switch", "main")
    base = commit(checkout, "New base work", newer="main only")
    git(checkout, "push", "origin", "main", "test", "factory/FE-1-menu")
    gh = tmp_path / "gh"
    gh.write_text(
        """#!/bin/sh
case "$1 $2" in
"repo view") echo team/pilot;;
"pr view")
  case "$*" in
    *headRefOid*)
      case "$MODE" in
        reject) exit 0;;
        changed) if [ -f "$MARK" ]; then exit 0; fi; touch "$MARK";;
      esac
      echo "$PAIR";;
    *) echo OPEN;;
  esac;;
"pr list") ;;
"pr create") echo "$*";;
*) exit 1;;
esac
"""
    )
    gh.chmod(0o755)

    def attempt(mode: str, *options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603  # fixture Git and fake GitHub CLI
            ["/bin/sh", str(SCRIPT), "1", *options],
            env={
                **ENV,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "PAIR": f"{base}:{head}",
                "MODE": mode,
                "MARK": str(tmp_path / "read"),
            },
            cwd=checkout,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    assert attempt("open", "test").returncode == 1
    assert attempt("open", "main", "--before-merge").returncode == 2
    assert attempt("reject", "test", "--before-merge").returncode == 1
    assert attempt("changed", "test", "--before-merge").returncode == 1
    assert not git(checkout, "ls-remote", "origin", "refs/heads/preview/*")
    branch = f"preview/test/pr-1-{head}"
    for _ in range(2):
        result = attempt("open", "test", "--before-merge")
        assert result.returncode == 0, result.stderr
        assert f"--draft --base test --head {branch}" in result.stdout
    git(checkout, "fetch", "origin", branch)
    assert git(checkout, "ls-tree", "--name-only", "FETCH_HEAD").splitlines() == [
        "menu",
        "readme.md",
        "tests",
    ]
    assert git(checkout, "rev-parse", "main") == base

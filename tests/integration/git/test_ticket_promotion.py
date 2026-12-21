"""The promotion helper moves the ticket's first-parent delta onto a divergent test branch."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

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


@dataclass
class Preview:
    checkout: Path
    base: str
    head: str
    common: str

    @property
    def branch(self) -> str:
        return f"preview/test/pr-1-{self.common}-{self.head}"

    def attempt(
        self, mode: str, *options: str, existing: str = "", base: str = ""
    ) -> subprocess.CompletedProcess[str]:
        folder = self.checkout.parent
        return subprocess.run(  # noqa: S603  # fixture Git and fake GitHub CLI
            ["/bin/sh", str(SCRIPT), "1", *options],
            env={
                **ENV,
                "PATH": f"{folder}:{os.environ['PATH']}",
                "GIT_ALLOW_PROTOCOL": "file",
                "PAIR": f"{base or self.base}:{self.head}",
                "EXISTING": existing,
                "MOCK_BARE": str(folder / "sample-origin.git"),
                "PREVIEW": self.branch,
                "MODE": mode,
                "MARK": str(folder / "read"),
            },
            cwd=self.checkout,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )


@pytest.fixture
def preview(tmp_path: Path) -> Preview:
    checkout = make_repo(tmp_path)
    git(checkout, "branch", "test")
    common = commit(checkout, "Unrelated work", unrelated="main only")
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
"repo view") touch "$MARK.gh"; echo team/pilot;;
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
"pr list")
  if [ "$MODE" = moved ]; then
    git --git-dir="$MOCK_BARE" update-ref "refs/heads/$PREVIEW" "${PAIR#*:}" || exit 1
  fi
  echo "$EXISTING";;
"pr create") echo "$*";;
*) exit 1;;
esac
"""
    )
    gh.chmod(0o755)

    return Preview(checkout, base, head, common)


def test_open_ticket_preview_is_opt_in_and_pinned_to_its_delta(preview: Preview) -> None:
    checkout, attempt = preview.checkout, preview.attempt
    assert attempt("open", "test").returncode == 1
    assert attempt("open", "main", "--before-merge").returncode == 2
    assert attempt("reject", "test", "--before-merge").returncode == 1
    assert attempt("changed", "test", "--before-merge").returncode == 1
    assert not git(checkout, "ls-remote", "origin", "refs/heads/preview/*")
    branch = preview.branch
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
    assert git(checkout, "rev-parse", "main") == preview.base


def test_preview_retry_verifies_source_and_existing_draft(preview: Preview) -> None:
    flags = ("test", "--before-merge")
    first = preview.attempt("open", *flags)
    assert first.returncode == 0, first.stderr
    checkout = preview.checkout
    tip = git(checkout, "ls-remote", "origin", f"refs/heads/{preview.branch}").split()[0]
    url = "https://github.com/team/pilot/pull/12"
    existing = f"OPEN false true {tip} {url}"
    result = preview.attempt("open", *flags, existing=existing)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == url
    assert "--draft" not in result.stdout
    for rejected in (
        f"CLOSED false true {tip} {url}",
        f"OPEN true true {tip} {url}",
        f"OPEN false false {tip} {url}",
        f"OPEN false true {preview.head} {url}",
    ):
        result = preview.attempt("open", *flags, existing=rejected)
        assert result.returncode == 1
        assert url not in result.stdout
        assert "--draft" not in result.stdout
    assert preview.attempt("changed", *flags, existing=existing).returncode == 1


def test_retargeted_source_does_not_reuse_an_old_preview(preview: Preview) -> None:
    flags = ("test", "--before-merge")
    first = preview.attempt("open", *flags)
    assert first.returncode == 0, first.stderr
    checkout = preview.checkout
    parent = git(checkout, "rev-parse", f"{preview.head}^")
    result = preview.attempt("open", *flags, base=parent)
    assert result.returncode == 0, result.stderr
    replacement = f"preview/test/pr-1-{parent}-{preview.head}"
    assert f"--draft --base test --head {replacement}" in result.stdout
    git(checkout, "fetch", "origin", replacement)
    assert git(checkout, "ls-tree", "--name-only", "FETCH_HEAD").splitlines() == [
        "readme.md",
        "tests",
    ]


def test_preview_rejects_matching_files_with_unrelated_history(preview: Preview) -> None:
    checkout = preview.checkout
    git(checkout, "switch", "-c", preview.branch, "test")
    commit(checkout, "Unrelated commit")
    tip = commit(checkout, "Matching files", menu="correct", tests="verified")
    git(checkout, "push", "origin", preview.branch)
    result = preview.attempt("open", "test", "--before-merge")
    assert result.returncode == 1
    assert "Existing promotion branch differs" in result.stderr
    assert "--draft" not in result.stdout
    assert git(checkout, "ls-remote", "origin", f"refs/heads/{preview.branch}").split()[0] == tip


def test_preview_refuses_a_branch_that_moved_before_opening_the_draft(preview: Preview) -> None:
    flags = ("test", "--before-merge")
    first = preview.attempt("open", *flags)
    assert first.returncode == 0, first.stderr
    result = preview.attempt("moved", *flags)
    assert result.returncode == 1
    assert "Preview branch changed" in result.stderr
    assert "--draft" not in result.stdout


def test_preview_does_not_pass_url_credentials_to_tools(preview: Preview) -> None:
    url = "https://example-user@github.invalid/team/pilot"
    git(preview.checkout, "remote", "set-url", "origin", url)
    result = preview.attempt("open", "test", "--before-merge")
    assert result.returncode == 1
    assert "credential-free" in result.stderr
    assert "example-user" not in result.stderr
    assert not (preview.checkout.parent / "read.gh").exists()

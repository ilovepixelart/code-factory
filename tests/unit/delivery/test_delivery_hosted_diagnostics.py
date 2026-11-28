"""Repair prompts get evidence for the exact Actions job associated with the requested PR head."""

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import override

import pytest

from code_factory.delivery.adapters import diagnostics
from code_factory.delivery.adapters.diagnostics import hosted_failure
from code_factory.delivery.adapters.gh import GhResult, GhRunner
from code_factory.platform.errors import UnavailableError

HEAD = "a" * 40
NEW_HEAD = "b" * 40
REPO = "octo/repo"
URL = f"https://github.com/{REPO}/pull/42"
JOB = f"https://github.com/{REPO}/actions/runs/180/job/912"
JOB_PATH = f"repos/{REPO}/actions/jobs/912"
CHECK = f"repos/{REPO}/check-runs/912"


class Github(GhRunner):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, ...]] = []
        self.entry = {
            "__typename": "CheckRun",
            "status": "COMPLETED",
            "conclusion": "FAILURE",
            "name": "Rollup Tests",
            "detailsUrl": JOB,
        }
        self.rollup: object = [self.entry]
        self.job: dict[str, object] = {
            "id": 912,
            "run_id": 180,
            "head_sha": HEAD,
            "name": "Integration tests",
            "status": "completed",
            "conclusion": "failure",
            "steps": [{"name": "Run pytest", "conclusion": "failure"}],
            "check_run_url": f"https://api.github.com/{CHECK}",
        }
        self.jobs: dict[str, object] = {JOB_PATH: self.job}
        self.annotations: object = [
            {"annotation_level": "failure", "message": "Process completed with exit code 1."},
            {
                "annotation_level": "failure",
                "path": "tests/test_labels.py",
                "start_line": 9,
                "message": "Expected shipping, got standard.\npassword=example-secret-value",
            },
        ]
        self.log: GhResult | OSError = GhResult(ok=False, stdout="", stderr="")
        self.head = HEAD
        self.final_head = HEAD

    @override
    async def run(self, root: Path, argv: Sequence[str], stdin: bytes | None = None) -> GhResult:
        del root, stdin
        assert tuple(argv) == (
            "api",
            "--hostname",
            "github.com",
            "--allow-escape-sequences",
            f"{JOB_PATH}/logs",
        )
        self.calls.append(tuple(argv))
        if isinstance(self.log, OSError):
            raise self.log
        return self.log

    @override
    async def run_json(self, root: Path, argv: Sequence[str]) -> object:
        del root
        command = tuple(argv)
        self.calls.append(command)
        match command:
            case ("pr", "view", "42", "--json", "url,headRefOid,statusCheckRollup"):
                return {"url": URL, "headRefOid": self.head, "statusCheckRollup": self.rollup}
            case ("pr", "view", "42", "--json", "url,headRefOid"):
                return {"url": URL, "headRefOid": self.final_head}
            case ("api", "--hostname", "github.com", endpoint) if endpoint in self.jobs:
                return self.jobs[endpoint]
            case ("api", "--hostname", "github.com", endpoint) if (
                endpoint == f"{CHECK}/annotations?per_page=5"
            ):
                if isinstance(self.annotations, UnavailableError):
                    raise self.annotations
                return self.annotations
            case _:
                pytest.fail(f"Unexpected gh call {command!r}")


async def test_the_verified_job_has_redacted_annotation_and_failed_step(tmp_path: Path) -> None:
    gh = Github()

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert HEAD in result
    assert JOB in result
    assert "Integration tests (failure)" in result
    assert "Failed step: Run pytest" in result
    assert "tests/test_labels.py:9: Expected shipping, got standard." in result
    assert "password=[redacted]" in result
    assert "example-secret-value" not in result
    assert len(gh.calls) == 4


async def test_unavailable_annotations_keep_verified_job_and_step(tmp_path: Path) -> None:
    gh = Github()
    gh.annotations = UnavailableError("no check annotations permission")

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert JOB in result
    assert "Failed step: Run pytest" in result
    assert "permission" not in result


@pytest.mark.parametrize(
    "details",
    [
        JOB.replace("github.com", "unknown.example"),
        JOB.replace(REPO, "unrelated/repo"),
        JOB + "?jump=913",
        JOB.replace("/job/", "/jobs/"),
        "https://github.com@unknown.example/octo/repo/actions/runs/180/job/912",
    ],
)
async def test_untrusted_job_links_never_become_api_calls(tmp_path: Path, details: str) -> None:
    gh = Github()
    gh.entry["detailsUrl"] = details

    assert await hosted_failure(gh, tmp_path, URL, HEAD) is None
    assert len(gh.calls) == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [("head_sha", NEW_HEAD), ("id", 913), ("run_id", 181), ("conclusion", "success")],
)
async def test_mismatched_job_evidence_never_reaches_the_prompt(
    tmp_path: Path, field: str, value: object
) -> None:
    gh = Github()
    gh.job[field] = value

    assert await hosted_failure(gh, tmp_path, URL, HEAD) is None
    assert len(gh.calls) == 2


async def test_old_pr_heads_before_and_during_evidence_collection(tmp_path: Path) -> None:
    gh = Github()
    gh.head = NEW_HEAD
    assert await hosted_failure(gh, tmp_path, URL, HEAD) is None
    assert len(gh.calls) == 1

    gh = Github()
    gh.final_head = NEW_HEAD
    assert await hosted_failure(gh, tmp_path, URL, HEAD) is None
    assert len(gh.calls) == 4


async def test_untrusted_pr_url_and_truncated_shas_fail_before_gh(tmp_path: Path) -> None:
    gh = Github()

    assert await hosted_failure(gh, tmp_path, URL.replace(REPO, "octo/.."), HEAD) is None
    assert await hosted_failure(gh, tmp_path, URL, HEAD[:8]) is None
    assert gh.calls == []


async def test_annotation_bounds_keep_shell_controls_and_tokens_out(tmp_path: Path) -> None:
    gh = Github()
    known_token = "github_pat_" + "a" * 22
    gh.annotations = [
        {"annotation_level": "failure", "message": "EXCESS" * 4000},
        {"annotation_level": "failure", "message": known_token},
        {
            "annotation_level": "failure",
            "message": "\x1b[31mBad composition\x1b[0m \u202e" + "x" * 2000,
        },
    ]

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert "Bad composition" in result
    assert len(result) < 650
    assert "\x1b" not in result
    assert "\u202e" not in result
    assert "EXCESS" not in result
    assert known_token not in result


async def test_generic_annotation_uses_only_sanitized_error_lines_from_job_log(
    tmp_path: Path,
) -> None:
    gh = Github()
    gh.annotations = [
        {"annotation_level": "failure", "message": "Process completed with exit code 1."}
    ]
    gh.log = GhResult(
        ok=True,
        stdout=(
            "token=not-relevant\n"
            + "unrelated info\n" * 9_000
            + "2026-11-28T13:15:02.123Z AssertionError: expected shipping, got standard\n"
            + "2026-11-28T13:15:02.124Z Error with API_KEY=not-a-real-key\n"
            + "2026-11-28T13:15:02.125Z ##[error]Process completed with exit code 1.\n"
        ),
        stderr="",
    )

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert "AssertionError: expected shipping, got standard" in result
    assert "API_KEY=[redacted]" in result
    assert "not-a-real-key" not in result
    assert "unrelated info" not in result
    assert any(command[-1] == f"{JOB_PATH}/logs" for command in gh.calls)


async def test_the_checkout_repository_must_match_even_for_a_shared_head(tmp_path: Path) -> None:
    gh = Github()
    other_pull = URL.replace(REPO, "unrelated/repo")

    assert await hosted_failure(gh, tmp_path, other_pull, HEAD) is None
    assert gh.calls == [("pr", "view", "42", "--json", "url,headRefOid,statusCheckRollup")]


async def test_factory_token_shapes_are_redacted_without_key_names(tmp_path: Path) -> None:
    gh = Github()
    synthetic = "cfr_" + "q" * 43
    gh.job["name"] = f"Integration {synthetic}"
    gh.annotations = [{"annotation_level": "failure", "message": f"Error near {synthetic}"}]

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert "Integration cfr_[redacted]" in result
    assert "Error near cfr_[redacted]" in result
    assert synthetic not in result


@pytest.mark.parametrize(
    "bad_rollup",
    [
        None,
        [
            None,
            {"__typename": "StatusContext", "status": "COMPLETED", "conclusion": "FAILURE"},
            {"__typename": "CheckRun", "status": "IN_PROGRESS", "conclusion": "FAILURE"},
            {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"},
            {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"},
        ],
    ],
)
async def test_invalid_rollups_make_no_job_requests(tmp_path: Path, bad_rollup: object) -> None:
    gh = Github()
    gh.rollup = bad_rollup

    assert await hosted_failure(gh, tmp_path, URL, HEAD) is None
    assert len(gh.calls) == 1


async def test_duplicate_checks_and_jobs_over_the_lookup_budget_are_ignored(tmp_path: Path) -> None:
    gh = Github()
    later_ids = (913, 914, 915)
    missing = [
        {**gh.entry, "detailsUrl": JOB.rsplit("/", 1)[0] + f"/{job_id}"} for job_id in later_ids
    ]
    gh.rollup = [gh.entry, gh.entry, *missing]
    for job_id in later_ids:
        gh.jobs[f"repos/{REPO}/actions/jobs/{job_id}"] = None

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert result.count(JOB) == 1
    requests = [argv[-1] for argv in gh.calls if "/actions/jobs/" in argv[-1]]
    assert requests == [
        JOB_PATH,
        f"repos/{REPO}/actions/jobs/913",
        f"repos/{REPO}/actions/jobs/914",
    ]


async def test_overall_timeout_discards_unconfirmed_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class SlowFinalRead(Github):
        @override
        async def run_json(self, root: Path, argv: Sequence[str]) -> object:
            if argv[-1] == "url,headRefOid":
                await asyncio.Event().wait()
            return await super().run_json(root, argv)

    monkeypatch.setattr(diagnostics, "_DEADLINE_S", 0)
    gh = SlowFinalRead()

    assert await hosted_failure(gh, tmp_path, URL, HEAD) is None
    assert any(argv[-1].startswith(CHECK) for argv in gh.calls)


async def test_untrusted_annotation_link_is_never_fetched(tmp_path: Path) -> None:
    gh = Github()
    gh.job.update(
        name=None,
        steps=[None, {"name": "Setup", "conclusion": "success"}, {"conclusion": "failure"}],
        check_run_url="https://api.github.com/repos/unknown/repo/check-runs/912",
    )
    gh.log = TimeoutError("job log did not respond")

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert "Rollup Tests (failure)" in result
    assert "Setup" not in result
    assert "job log did not respond" not in result
    assert all("annotations?" not in argv[-1] for argv in gh.calls)


async def test_malformed_warning_and_over_budget_annotations_are_ignored(tmp_path: Path) -> None:
    gh = Github()
    gh.job.update(name=None, steps=None)
    gh.entry["name"] = ""
    gh.annotations = [
        None,
        {"annotation_level": "warning", "message": "warning must not be repair evidence"},
        {"annotation_level": "failure", "message": None},
        {"annotation_level": "failure", "message": ""},
        {"annotation_level": "failure", "message": "Process completed with exit code 1."},
        {"annotation_level": "failure", "message": "failure outside the annotation budget"},
    ]

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert "Job 912 (failure)" in result
    assert "Process completed with exit code 1." in result
    assert "warning must not" not in result
    assert "outside the annotation budget" not in result


async def test_small_logs_skip_markers_credentials_and_repeated_errors(tmp_path: Path) -> None:
    gh = Github()
    gh.annotations = []
    gh.log = GhResult(
        ok=True,
        stdout=(
            "non-diagnostic line\n"
            "Failure: one dependency reports a problem\n"
            "Failure: one dependency reports a problem\n"
            "Process completed with exit code 1.\n"
            "Error: github_pat_" + "q" * 22 + "\n"
        ),
        stderr="",
    )

    result = await hosted_failure(gh, tmp_path, URL, HEAD)

    assert result is not None
    assert result.count("one dependency reports a problem") == 1
    assert "github_pat_" not in result
    assert "Process completed" not in result
    assert "non-diagnostic" not in result

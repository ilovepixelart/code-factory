"""An A rating alone does not prove there are zero issues."""

import runpy
import time

import httpx
import pytest

from repo_files import ROOT

check = runpy.run_path(str(ROOT / "scripts/check_sonar.py"))["check"]
CLEAN = {"bugs": 0, "vulnerabilities": 0, "codeSmells": 0}
PR = {"key": "258", "commit": {"sha": "tested"}, "status": CLEAN}


@pytest.mark.parametrize("kind", list(CLEAN))
def test_a_single_issue_blocks_an_otherwise_green_scan(kind: str) -> None:
    row = PR | {"status": CLEAN | {kind: 1, "qualityGateStatus": "OK"}}
    assert check({"pullRequests": [row]}, "258", "tested") == 1


def test_only_the_requested_pr_and_revision_can_pass() -> None:
    payload = {"pullRequests": [PR | {"key": "257"}, PR]}
    assert check(payload, "258", "tested") == 0
    with pytest.raises(ValueError, match="no SonarCloud analysis"):
        check(payload, "258", "newer")


@pytest.mark.parametrize("value", [-1, None, "0", False])
def test_invalid_counts_fail_closed(value: object) -> None:
    row = PR | {"status": CLEAN | {"bugs": value}}
    with pytest.raises(ValueError, match="invalid"):
        check({"pullRequests": [row]}, "258", "tested")


@pytest.mark.parametrize(("issues", "expected"), [(0, 0), (1, 1)])
def test_gate_retries_until_commit_is_available(
    monkeypatch: pytest.MonkeyPatch, issues: int, expected: int
) -> None:
    row = PR | {"status": CLEAN | {"bugs": issues}}
    replies = iter([{}, {"pullRequests": []}, {"pullRequests": [row]}])
    sleeps: list[int] = []
    monkeypatch.setenv("PR_NUMBER", "258")
    monkeypatch.setenv("PR_HEAD", "tested")
    monkeypatch.setattr(time, "sleep", sleeps.append)

    def get(url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, json=next(replies), request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    main = runpy.run_path(str(ROOT / "scripts/check_sonar.py"))["main"]
    assert main() == expected
    assert sleeps == [5, 5]


def test_outage_fails_after_bounded_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(*_args: object, **_kwargs: object) -> None:
        raise httpx.ConnectError("offline")

    sleeps: list[int] = []
    monkeypatch.setenv("PR_NUMBER", "258")
    monkeypatch.setenv("PR_HEAD", "tested")
    monkeypatch.setattr(time, "sleep", sleeps.append)
    monkeypatch.setattr(httpx, "get", offline)
    main = runpy.run_path(str(ROOT / "scripts/check_sonar.py"))["main"]
    assert main() == 1
    assert sleeps == [5, 5, 5]

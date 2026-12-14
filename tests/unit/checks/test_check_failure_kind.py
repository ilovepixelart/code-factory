"""Conservative routing of nonzero check exits."""

import pytest

from code_factory.checks.rules.recovery import failure_kind


@pytest.mark.parametrize(
    "line",
    [
        "ERR_PNPM_META_FETCH_FAIL GET https://registry.example EAI_AGAIN",
        "npm ERR! 503 Service Unavailable - GET https://registry.example",
        "OSError: [Errno 28] No space left on device",
        "curl: (6) Could not resolve host: registry.example",
    ],
)
def test_infrastructure_requires_a_failed_command(line: str) -> None:
    assert failure_kind(1, line) == "infrastructure"
    assert failure_kind(0, line) == ""
    assert failure_kind(137, line) == ""


def test_test_names_and_missing_packages_do_not_excuse_defects() -> None:
    assert failure_kind(1, "FAILED tests/test_EAI_AGAIN.py") == "code"
    assert failure_kind(1, "npm error 404 Not Found - GET https://registry.example") == "code"
    assert failure_kind(1, None) == "code"

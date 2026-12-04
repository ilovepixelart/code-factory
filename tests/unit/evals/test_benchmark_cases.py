"""A runner must report a complete partition of test case outcomes."""

import pytest
from pydantic import ValidationError

from code_factory.evals.models.benchmark_cases import BenchmarkCases


@pytest.mark.parametrize("invalid", [-1, 1.5, False, "1"])
def test_case_counts_require_nonnegative_integers(invalid: object) -> None:
    with pytest.raises(ValidationError, match="passed"):
        BenchmarkCases.model_validate(
            {"passed": invalid, "failed": 0, "skipped": 0, "cancelled": 0}
        )


def test_missing_outcomes_are_not_assumed_zero() -> None:
    with pytest.raises(ValidationError, match="cancelled"):
        BenchmarkCases.model_validate({"passed": 0, "failed": 0, "skipped": 0})

"""Configuration and repair diagnostics of opt-in repository checks."""

import pytest

from code_factory.checks.models import Scope
from code_factory.checks.service.config import run_config
from code_factory.settings.rules import config_problems, lenient_config
from code_factory.stages.rules import read_log


@pytest.mark.parametrize(
    "entries",
    [
        "format='fix'",
        "lint='check'",
        "command='true'\ncoverage=1",
        "command='true'\nformat='fix'\nformat_check='verify'\n[agents]\nsandbox=false",
    ],
)
def test_invalid_quality_settings_never_launch_a_writer_or_drop_the_gate(entries: str) -> None:
    text = "[checks]\n" + entries
    assert config_problems("config", text)
    config = run_config(lenient_config(text))
    assert config.quality
    assert config.formatter is None
    assert "config check" in config.command(Scope.REACHED)


def test_quality_diagnostics_quote_only_the_failed_phase_and_bound_its_context() -> None:
    lines = [
        "gate: quality-format starts",
        "unrelated",
        "gate: quality-lint starts",
        *(f"mod.py:{n} F401" for n in range(12)),
        "gate: quality-lint failed (exit 1)",
    ]
    assert read_log("\n".join(lines)).failing_lines == [lines[-1], *lines[-9:-1]]

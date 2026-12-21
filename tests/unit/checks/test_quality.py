"""Configuration and repair diagnostics of opt-in repository checks."""

import subprocess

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


@pytest.mark.parametrize("scope", list(Scope))
@pytest.mark.parametrize("existing", ["", "--trace-warnings"])
def test_heap_limit_applies_only_to_the_check_shell(scope: Scope, existing: str) -> None:
    text = """[checks]
command = 'echo "$NODE_OPTIONS"'
main = 'echo "$NODE_OPTIONS"'
fast = 'echo "$NODE_OPTIONS"'
"""
    plain = run_config(lenient_config(text))
    bounded = run_config(lenient_config(text + "node_heap_mib = 1536"))
    assert plain.launch_command(scope) == bounded.command(scope)
    assert plain.main_revision() != bounded.main_revision()
    env = {"NODE_OPTIONS": existing} if existing else {}
    result = subprocess.run(  # noqa: S603  # fixed, synthetic echo command
        ["/bin/sh", "-ec", bounded.launch_command(scope)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    assert result.stdout.strip() == f"{existing} --max-old-space-size=1536".strip()


@pytest.mark.parametrize("value", ["127", "65537", "true", '"123; echo injected"'])
def test_invalid_heap_limits_never_reach_the_check_shell(value: str) -> None:
    text = f"[checks]\ncommand='true'\nnode_heap_mib={value}"
    assert config_problems("config", text)
    assert run_config(lenient_config(text)).launch_command(Scope.REACHED) == "true"

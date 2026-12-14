"""Validation of repository-provided Claude post-edit hooks."""

import json

import pytest

from code_factory.platform.errors import UnavailableError
from code_factory.runs.service.project_hooks import commit_groups, edit_groups


@pytest.mark.parametrize("text", ["{}", "null", "not json", '{"hooks":{"PostToolUse":{}}}'])
def test_unusable_hook_configuration_is_refused(text: str) -> None:
    with pytest.raises(UnavailableError):
        edit_groups(text)


def test_a_conditional_hook_is_never_imported_as_an_unconditional_command() -> None:
    group = {
        "matcher": "Edit",
        "if": "something",
        "hooks": [{"type": "command", "command": "lint"}],
    }
    with pytest.raises(UnavailableError):
        edit_groups(json.dumps({"hooks": {"PostToolUse": [group]}}))


@pytest.mark.parametrize("options", [{"async": True}, {"if": "Bash(git push *)"}, {"type": "http"}])
def test_guards_must_be_synchronous_commit_commands(options: dict[str, object]) -> None:
    hook = {"type": "command", "command": "guard", **options}
    group = {"matcher": "Bash", "hooks": [hook]}
    text = json.dumps({"hooks": {"PreToolUse": [group]}})
    with pytest.raises(UnavailableError, match="PreToolUse"):
        commit_groups(text)


def test_non_shell_hooks_do_not_satisfy_the_commit_opt_in() -> None:
    text = json.dumps({"hooks": {"PreToolUse": [{"matcher": "Write", "hooks": []}]}})
    with pytest.raises(UnavailableError, match="No Bash"):
        commit_groups(text)

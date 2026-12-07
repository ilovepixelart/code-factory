"""Validation of repository-provided Claude post-edit hooks."""

import json

import pytest

from code_factory.platform.errors import UnavailableError
from code_factory.runs.service.project_hooks import edit_groups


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

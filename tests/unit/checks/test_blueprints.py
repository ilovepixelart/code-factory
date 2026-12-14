"""Selection is deterministic, versioned, and limited to trusted named cases."""

import json
import shlex

import pytest

from code_factory.checks.rules.blueprints import regression_command, select_blueprint

ENTRY = ("bug-fix", "ui", "verify")
PROOF = {"request_sha256": "b" * 64, "commit": "a" * 40, "files": {"test.py": "c" * 64}}


def test_only_matching_bugs_are_selected_and_changed_commands_get_new_revisions() -> None:
    assert select_blueprint("feature", ["ui"], [ENTRY], "suite") is None
    assert select_blueprint("bug", [], [ENTRY], "suite") is None
    first = select_blueprint("bug", ["ui"], [ENTRY], "suite")
    changed = select_blueprint("bug", ["ui"], [ENTRY], "new-suite")
    assert first is not None
    assert changed is not None
    assert first.revision != changed.revision
    assert first == select_blueprint("bug", ["new", "ui"], [ENTRY], "suite")
    with pytest.raises(ValueError, match="multiple blueprints"):
        select_blueprint("bug", ["ui"], [ENTRY, ("bug-fix", "*", "other")], "suite")
    with pytest.raises(ValueError, match="requires"):
        select_blueprint("bug", ["ui"], [ENTRY], "")


@pytest.mark.parametrize("nodes", [[], ["elsewhere.py::test_other"], ["-q"], [1], ["test.py::x\0"]])
def test_regression_runner_rejects_unsealed_cases(nodes: list[object]) -> None:
    selected = select_blueprint("bug", ["ui"], [ENTRY], "suite")
    assert selected is not None
    proof = json.dumps({**PROOF, "nodes": nodes})
    with pytest.raises(ValueError, match="regression"):
        regression_command(selected, proof)


def test_case_names_are_quoted_as_single_arguments() -> None:
    selected = select_blueprint("bug", ["ui"], [ENTRY], "suite")
    assert selected is not None
    node = "test.py::test_name[case ' with spaces]"
    assert shlex.split(regression_command(selected, json.dumps({**PROOF, "nodes": [node]}))) == [
        "verify",
        node,
    ]

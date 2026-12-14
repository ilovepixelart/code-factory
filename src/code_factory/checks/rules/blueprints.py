"""Approved profiles, their selection and evidence. Ticket text is never a command."""

import hashlib
import json
import shlex
from collections.abc import Sequence
from dataclasses import dataclass

from code_factory.checks.rules.spec import receipt_files

PROFILE = "bug-fix"
VERSION = 1
_GUIDANCE = {
    "spec": (
        "Record reproduction steps, affected view or component, actual and expected behavior, "
        "and a named regression case. Commit the failing test before implementation. "
        "Use the owner verifier for the expected failure."
    ),
    "build": (
        "Fix the reproduced defect without changing the sealed regression tests. "
        "Run the named cases and repository checks."
    ),
    "review": (
        "Compare the original reproduction and expected behavior with the fix. "
        "Check the sealed regression cases passed on this exact commit."
    ),
}


@dataclass(frozen=True)
class Blueprint:
    """A content revision binds the approved runner and required check to the profile."""

    revision: str
    reason: str
    regression: str
    command: str

    def guidance(self, stage: str) -> str:
        """The stage instruction for this profile."""
        role = "spec" if stage == "read" else stage
        instruction = _GUIDANCE.get(role, _GUIDANCE["review"])
        return f"Bug-fix blueprint v{VERSION} ({self.revision[:12]}). {instruction}"


def select_blueprint(
    kind: str, labels: Sequence[str], entries: Sequence[tuple[str, str, str]], command: str
) -> Blueprint | None:
    """Select exactly one matching label or preserve ordinary dispatch."""
    if kind != "bug":
        return None
    if any(not entry[1] for entry in entries):
        msg = "invalid blueprint configuration, run code-factory config check"
        raise ValueError(msg)
    matches = [entry for entry in entries if entry[1] == "*" or entry[1] in labels]
    if not matches:
        return None
    if len(matches) > 1:
        msg = "multiple blueprints match this bug, keep one matching label in config.toml"
        raise ValueError(msg)
    profile, label, regression = matches[0]
    if profile != PROFILE or not label or not regression.strip() or not command.strip():
        msg = "bug-fix requires a label, regression runner and [checks] command in config.toml"
        raise ValueError(msg)
    content = json.dumps([VERSION, profile, label, regression, command])
    revision = hashlib.sha256(content.encode()).hexdigest()
    return Blueprint(
        revision, f"{profile} v{VERSION}, type bug, label {label}", regression, command
    )


def regression_command(blueprint: Blueprint, receipt: str | None) -> str:
    """Use only case names from the validated owner proof as quoted positional arguments."""
    if receipt is None:
        msg = "bug-fix requires a sealed expected-failure receipt before Build"
        raise ValueError(msg)
    _, paths = receipt_files(receipt)
    data = json.loads(receipt)
    nodes = data.get("nodes")
    if not data.get("request_sha256") or not isinstance(nodes, list) or not nodes:
        msg = "bug-fix requires named regression cases from an owner verifier"
        raise ValueError(msg)
    cases: list[str] = []
    for node in nodes:
        if (
            not isinstance(node, str)
            or node.startswith("-")
            or "\0" in node
            or node.split("::", 1)[0] not in paths
        ):
            msg = "each regression case must identify a sealed test file"
            raise ValueError(msg)
        cases.append(node)
    return f"{blueprint.regression} {shlex.join(cases)}"

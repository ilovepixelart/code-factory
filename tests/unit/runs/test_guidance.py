"""Portable discovery honors invocation controls and keeps bodies out of hints."""

import pytest

from code_factory.runs.rules.guidance import allowed, description, prompt


@pytest.mark.parametrize(
    "policy", ["[", "[]", "policy: false", "policy: {allow_implicit_invocation: false}"]
)
def test_unusable_or_manual_policy(policy: str) -> None:
    assert description("Markdown", policy) is None


@pytest.mark.parametrize(
    "header",
    ["---\nno closing delimiter", "---\n[]\n---", "---\ndisable-model-invocation: true\n---"],
)
def test_skip_invalid_or_manual_skill(header: str) -> None:
    assert description(header, None) is None


def test_hint() -> None:
    assert (
        description("---\ndescription: >\n  Check\n  orders\n---\nbody", "policy: {}")
        == "Check orders"
    )
    assert description("---\n---\nbody", "") == ""
    assert description("body", None) == ""
    assert description("---\ndescription: " + "a" * 500 + "\n---", None) == "a" * 240
    assert prompt("commit", [], []) == ""


def test_paths() -> None:
    assert allowed("AGENTS.md")
    assert allowed(".claude/rules/components/list.md")
    assert allowed(".agents/skills/orders/SKILL.md")
    assert not allowed(".agents/skills/../SKILL.md")
    assert not allowed(".claude/settings.json")

"""Portable discovery honors invocation controls and keeps bodies out of hints."""

import pytest

from code_factory.runs.rules.guidance import (
    allowed,
    candidates,
    complete_header,
    description,
    prompt,
)


@pytest.mark.parametrize(
    "policy", ["[", "[]", "policy: false", "policy: {allow_implicit_invocation: false}"]
)
def test_unusable_or_manual_policy(policy: str) -> None:
    assert description("Markdown", policy) is None


@pytest.mark.parametrize(
    "header",
    [
        "\ufeff---\r\ndisable-model-invocation: true\r\n---",
        "---\nno closing delimiter",
        "---\n[]\n---",
        "---\ndisable-model-invocation: true\n---",
    ],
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


def test_priority_uses_words_and_stable_path_order() -> None:
    unrelated = ".agents/skills/preorders/SKILL.md"
    one = ".agents/skills/orders/SKILL.md"
    other = ".claude/skills/orders/SKILL.md"
    both = ".claude/skills/orders_review/SKILL.md"
    files = {unrelated, one, other, both, "AGENTS.md"}
    assert candidates(files, "Orders-review orders", {}) == [both, one, other, unrelated]


def test_rank_by_front_matter_without_matching_examples() -> None:
    first = ".agents/skills/a/SKILL.md"
    last = ".agents/skills/z/SKILL.md"
    prefixes = {
        first: "---\nname: a\n---\ndescription: order form",
        last: "---\nname: z\ndescription: >\n  order form\n---",
    }
    assert candidates(set(prefixes), "order form", prefixes) == [last, first]
    assert complete_header(prefixes[last])
    assert not complete_header("---\nname: z\n")
    assert not complete_header("")


def test_description_promotes_last_of_two_thousand_skills() -> None:
    target = ".claude/skills/zzz/SKILL.md"
    files = {f".claude/skills/example-{number:04}/SKILL.md" for number in range(1999)}
    files.add(target)
    task = "runtime trial"
    prefixes = {target: "---\nname: zzz\ndescription: Implement runtime_probe.py answers.\n---"}
    assert candidates(files, task, {})[-1] == target
    assert candidates(files, task, prefixes)[0] == target


def test_escaped_control_characters_cannot_break_launch() -> None:
    content = '---\ndescription: "Check\\0forms\\uD800now"\n---'
    assert description(content, None) == "Check forms now"
    assert description("body", "#" * 20_000) is None

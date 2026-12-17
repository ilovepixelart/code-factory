"""Portable discovery honors invocation controls and keeps bodies out of hints."""

import pytest

from code_factory.runs.rules.guidance import (
    MAX_CANDIDATES,
    allowed,
    candidates,
    complete_header,
    description,
    prompt,
    skill_index,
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


def test_ticket_specific_hints_outrank_generic_stage_names() -> None:
    generic = ".agents/skills/build/SKILL.md"
    match = ".claude/skills/zzz/SKILL.md"
    paths = {generic, match}
    for task, phrase in (
        ("修复 导出", "导出"),
        ("Fix HTTPClient", "client"),
        ("\uff21\uff30\uff29", "api"),
    ):
        prefixes = {match: f"---\ndescription: {phrase}\n---"}
        assert candidates(paths, task, prefixes, stage="build") == [match, generic]
    assert candidates(paths, "", {}, stage="build") == [generic, match]


def test_compact_index_keeps_every_path_and_skips_oversized_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = [f".agents/skills/{i}/SKILL.md" for i in range(3)]
    hint = "检查输出"
    expected = f"- {paths[0]}, {paths[2]}  {hint}"
    monkeypatch.setattr("code_factory.runs.rules.guidance.INDEX_BYTES", len(expected.encode()) + 1)
    lines, offered = skill_index(
        [(paths[0], hint), (paths[1], "語" * 240), (paths[2], hint)], partial=False
    )
    assert offered == (paths[0], paths[2])
    assert lines[0] == expected
    assert "Partial skill index" in lines[1]


def test_specific_description_survives_stage_heavy_catalog() -> None:
    target = ".claude/skills/zzz/SKILL.md"
    files = {f".agents/skills/build-{i}/SKILL.md" for i in range(MAX_CANDIDATES)}
    files.add(target)
    prefixes = {target: "---\ndescription: Validate invoices\n---"}
    ranked = candidates(files, "Generate invoice PDFs for invoices", prefixes, stage="build")
    assert ranked[0] == target

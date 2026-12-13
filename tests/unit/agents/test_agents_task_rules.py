"""The built-in task of each stage and how a repository's own, the placeholders and the suffixes
reach it. Each named tool must exist and be available to the stage that receives the task."""

import hashlib

import pytest

from code_factory.agents.rules.fence import digest
from code_factory.agents.rules.tasks import (
    BOARD_SHIPS,
    STAGES,
    built_in_task,
    fill_task,
    plan_first,
    review_guide_note,
    rules_in_use_note,
    stage_instructions,
    stage_task,
)
from code_factory.platform.mcp.policy import TOOLS
from mcp_names import tools_named, unknown_tools

OLD_NAME = "whole" + "cycle"  # built from parts: the repository names it nowhere
LIMITS = "Report in at most 8 lines."


def test_there_are_five_built_in_stages_and_the_three_review_roles() -> None:
    assert STAGES == ("spec", "build", "review", "critique", "read", "qa", "security", "tests")


def test_an_unknown_stage_gets_builds_task() -> None:
    assert built_in_task("deploy") == built_in_task("build")
    assert built_in_task("") == built_in_task("build")


@pytest.mark.parametrize("stage", ["spec", "build", "review"])
def test_the_working_limits_close_the_tasks_that_change_files(stage: str) -> None:
    assert built_in_task(stage).endswith(LIMITS)


@pytest.mark.parametrize("stage", STAGES)
def test_default_tasks_need_no_named_skills(stage: str) -> None:
    task = stage_instructions("", stage)
    for skill in (
        "write-requirements",
        "make-mock",
        "write-spec",
        "write-uat",
        "build-ticket",
        "tdd",
    ):
        assert f"`{skill}`" not in task
    assert "`review` skill" not in task


def test_a_repository_can_name_a_skill_in_its_own_task() -> None:
    custom = "Use the installed `build-ticket` skill."
    assert stage_instructions(custom, "build") == custom


@pytest.mark.parametrize("stage", ["review", "qa", "security", "tests"])
def test_default_review_tasks_name_the_local_git_base_fallback(stage: str) -> None:
    task = stage_instructions("", stage)
    assert "Use the default branch's remote-tracking ref if it exists" in task
    assert "otherwise use its local branch" in task
    assert "Compare from its merge base with the ticket branch." in task


def test_test_reviewer_distinguishes_changed_and_preserved_behaviour() -> None:
    task = stage_instructions("", "tests")
    assert (
        "For new or changed behaviour, check that the test fails on the old implementation." in task
    )
    assert "For behaviour the spec preserves, passing on both revisions is expected." in task
    assert "Verify the assertion would catch a regression" in task


def test_the_spec_task_writes_four_documents_with_write_document() -> None:
    task = built_in_task("spec")
    assert "`write_document`" in task
    for name in ("requirements", "spec", "uat", "mock"):
        assert f"`{name}`" in task
    assert "{id}-R1" in task


def test_spec_and_build_use_the_same_ticket_test_pattern() -> None:
    for stage in ("spec", "build"):
        task = built_in_task(stage)
        default = fill_task(task, "CF-7", "", "")
        assert "the repository's existing test layout" in default
        assert "its test runner discovers" in default
        assert "tests/*" not in default
        assert "tests/e2e/*" not in default
        configured = fill_task(task, "CF-7", "checks/*.py, *_test.go", "journeys/*.go")
        assert "checks/*.py" in configured
        assert "*_test.go" in configured
        assert "journeys/*.go" in configured
    spec = fill_task(built_in_task("spec"), "CF-7", "", "")
    assert "conflicts with an explicit ticket test pattern" in spec


def test_the_review_task_writes_the_review_document_with_severity_and_rule_tags() -> None:
    task = built_in_task("review")
    assert "`submit_review`" in task
    assert "`write_document`" not in task
    for word in ("blocker", "major", "minor", "nit", "`rule`", "prior_id", "pass", "changes"):
        assert word in task


def test_the_build_task_commits_and_never_pushes_and_may_dismiss_a_finding() -> None:
    task = built_in_task("build")
    assert "{test_layout}" in task
    assert "Do not push" in task
    assert "`dismiss_finding`" in task


@pytest.mark.parametrize("stage", STAGES)
def test_a_task_names_no_ticket_file_folder_or_old_command(stage: str) -> None:
    task = built_in_task(stage)
    for gone in (
        "{folder}",
        OLD_NAME,
        "review.md",
        "Verdict:",
        "ticket.md",
        ".ticket",
        " save ",
    ):
        assert gone not in task


@pytest.mark.parametrize("stage", STAGES)
def test_every_tool_a_task_names_is_in_the_run_tool_list(stage: str) -> None:
    task = built_in_task(stage)
    allowed = {name for name, rule in TOOLS.items() if rule.run is None or stage in rule.run}
    assert unknown_tools(task, set(), TOOLS) == set()
    assert tools_named(task, TOOLS) <= allowed


def test_placeholders_are_replaced_by_name_and_defaults_apply_to_empty_patterns() -> None:
    filled = fill_task("{id} {tests} {e2e} {id} {folder} {other}", "CF-7", "", "")
    assert filled == "CF-7 tests/* tests/e2e/* CF-7 {folder} {other}"
    assert fill_task("{tests}|{e2e}", "CF-7", "a/*", "b/*") == "a/*|b/*"


def test_a_ticket_id_holding_a_placeholder_is_not_expanded_again() -> None:
    assert fill_task("{id} {tests}", "{tests}", "x", "") == "{tests} x"


def test_the_repositorys_own_task_replaces_the_built_in_one() -> None:
    assert stage_instructions("My own {id}", "build") == "My own {id}"
    assert stage_instructions("", "build") == built_in_task("build")
    assert stage_instructions("   \n", "review") == built_in_task("review")


def test_the_digest_names_a_task_by_the_first_12_hex_of_its_sha256() -> None:
    assert digest("abc") == hashlib.sha256(b"abc").hexdigest()[:12]
    assert (
        digest(built_in_task("build"))
        == hashlib.sha256(built_in_task("build").encode()).hexdigest()[:12]
    )


def test_a_build_task_gets_the_plan_first_and_the_ship_sentences_in_that_order() -> None:
    plain = stage_task("T", "build")
    assert plain == "T"
    both = stage_task("T", "build", plan=plan_first("CF-3", "plan"), ships=True)
    assert both == f"T\n\n{plan_first('CF-3', 'plan')}\n\n{BOARD_SHIPS}"
    assert "CF-3" in plan_first("CF-3", "plan")
    assert "`write_document`" in plan_first("CF-3", "plan")
    assert "pushes the branch" in BOARD_SHIPS


def test_only_a_review_task_gets_the_rules_in_use_and_the_review_guide() -> None:
    rules = rules_in_use_note(["no-sleeps", "no-mocks"])
    guide = review_guide_note("main", "Be strict.")
    assert rules == (
        "Rule names already in use, most used first (set the finding's `rule` field, "
        "reusing one of these when it is the same rule): no-sleeps, no-mocks"
    )
    assert rules_in_use_note([]) == ""
    assert guide.startswith("The repository's review guide (")
    assert guide.endswith("Apply it:\nBe strict.")
    assert stage_task("T", "review", rules=rules, guide=guide) == f"T\n\n{rules}\n\n{guide}"
    assert stage_task("T", "review") == "T"
    assert stage_task("T", "spec", rules=rules, guide=guide, ships=True) == "T"
    assert stage_task("T", "build", rules=rules, guide=guide) == "T"


@pytest.mark.parametrize("stage", ["read", "critique"])
def test_secondary_readers_route_routine_feedback_to_activity(stage: str) -> None:
    task = built_in_task(stage)
    assert "use `post_note`" in task
    assert "`ask_question` only for an unresolved owner decision" in task
    assert "`list_activity`" in built_in_task("build")


def test_build_can_update_a_stale_expectation_when_the_spec_resolves_it() -> None:
    task = built_in_task("build")
    assert "explicitly changed by the approved spec" in task
    assert "preserve coverage of unaffected behavior" in task
    assert "still ambiguous after checking the spec and prior answers" in task


def test_worked_examples_follow_the_requirement_through_delivery() -> None:
    spec = fill_task(built_in_task("spec"), "CF-7", "", "")
    assert "observable result" in spec
    assert "worked example" in spec
    assert "IMPORT_HISTORY becomes import" in spec
    assert "Do not invent" in spec
    assert "counterexample" in built_in_task("read")
    assert "another input" in built_in_task("build")
    assert "verify the rule beyond the example" in built_in_task("review")

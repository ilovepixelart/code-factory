"""The task of each stage of a run: built in, replaced by the repository's own, filled and ended.

A task names the board's MCP tools (`write_document`, `post_note`, `dismiss_finding`); a test
compares every tool it names with the tool list a run is given. Documents are written with
`write_document`, never as files.
"""

from code_factory.agents.rules.fence import one_line
from code_factory.agents.rules.harness import IDENTIFIER

STAGES = ("spec", "build", "review", "critique", "read", "qa", "security", "tests")

_LIMITS = (
    " Commit after each green test. Test only what the change reaches, once. A test that fails "
    "then passes on one rerun is named in the report and left, with no stress runs. After a fix "
    "fails twice, stop and report rather than loop. Report in at most 8 lines."
)

_REVIEW_BASE = (
    "Use the default branch's remote-tracking ref if it exists, and otherwise use its local "
    "branch. Compare from its merge base with the ticket branch. "
)

_TEST_LAYOUT = (
    "Follow {e2e_layout} for end-to-end tests and {test_layout} for other tests. "
    "If neither the ticket nor the repository sets a layout, choose paths its test runner "
    "discovers. "
)

_SPEC = (
    "Write the ticket's documents in this order, each with `write_document`: `requirements`, "
    "the problem and a `## Requirements` table with columns ID, Requirement and Named check. "
    "Use one row per requirement ({id}-R1, {id}-R2, ...), preserving explicit acceptance "
    "criteria and source IDs in the description. State the observable result and name its test. "
    "For a rule with "
    "more than one plausible interpretation, include a worked example in the requirement. "
    "State the general rule first, then give an input and its expected result. For example, "
    "keep the text before the first underscore and lowercase it, so IMPORT_HISTORY becomes "
    "import. Do not invent behavior for unspecified cases. "
    + _TEST_LAYOUT
    + "Use `ask_question` before finalizing the spec if a required path conflicts with an explicit "
    "ticket test pattern and the requirement cannot otherwise be met. For a ticket "
    "labelled ui, write the `mock`, marking each part with the requirement it shows. "
    "Write the `spec` with the technical design and its decisions, ending with a "
    "`## Blast radius` section naming the modules, files, public interfaces and stored data the "
    "change touches and what could break, which Build waits for. Write the acceptance cases in "
    "`uat` for tickets other than refactors, upgrades or docs changes." + _LIMITS
)

_BUILD = (
    "Read ticket activity with `list_activity` for reader and critic notes. Apply each correction "
    "consistent with the approved requirements and record the evidence or explain any "
    "disagreement. "
    "Develop the ticket, tests first: write the tests the spec names. "
    "Turn each worked example into an assertion in its named test. Check another input "
    "where the same rule applies to catch hard-coded results. "
    + _TEST_LAYOUT
    + "Watch the new tests fail; then implement the smallest code that makes them pass. "
    "Continue until the tests and the project's checks pass. Never remove or loosen an existing "
    "test to make it pass. When an existing test asserts behavior explicitly changed by the "
    "approved spec, update its assertion to verify the new requirement and preserve coverage "
    "of unaffected behavior. If the intended behavior is still ambiguous after checking the "
    "spec and prior answers, ask the owner with `ask_question`. Answer a review finding you "
    "disagree with using `dismiss_finding` "
    "and give a reason. Fix the findings you agree with. Before your last commit, review your "
    "own diff against the ticket's requirements. Then fix and commit "
    "what you find. Last, append to the `notes` document a `## Behaviour` section: a table of what"
    " behaves differently, before and after, each row naming the test that shows it, then, where "
    "the project measures coverage, the coverage of the changed files before and after; it opens "
    "the pull request's description. Do not push." + _LIMITS
)

_REVIEW = (
    "Review the work on this ticket's branch against its requirements. Read its `spec` with "
    "`read_document` and inspect the branch diff. Where a worked example is given, "
    "verify the rule beyond the example using a different input. "
    + _REVIEW_BASE
    + "For each requirement, match the claimed behavior to evidence on this revision. "
    "Report missing evidence separately from an observed failure. Never infer a pass from "
    "an unavailable check or a prior revision. "
    "Call `submit_review` once with your summary and verdict: pass with no findings, or changes "
    "with one structured finding per missing, untested or wrong requirement. Give each finding "
    "a severity (blocker, major, minor or nit), text, and a requirement_id or path and line. "
    "Optionally set `rule` to a stable name of at most 40 characters, using lowercase words "
    "joined by hyphens. A blocker or major finding citing only unchanged files and no requirement "
    "id is recorded as pre-existing; cite the changed line that causes the defect. "
    "Read earlier findings in the ticket activity. For a continuing finding set prior_id "
    "to its existing id (for example F2). Raise a fixed or dismissed one again only when the "
    "change brings it back. Findings the owner dismissed on other tickets are context, checked "
    "against the current diff: still raise a finding when this change shows the problem; they "
    "never lower the severity of, or suppress, a security finding. Change no other file." + _LIMITS
)

_SECOND_READER_FEEDBACK = (
    "For routine engineering decisions such as test placement, fixture design or reproducing "
    "a check, use `post_note` with the affected item, recommended correction and verification. "
    "Use `ask_question` only for an unresolved owner decision that materially changes promised "
    "behavior, scope or authorization. Name the conflicting evidence and alternatives. "
    "When there are no objections, finish without posting. Change no files."
)

_CRITIQUE = (
    "Read this ticket's plan as one who did not write it: the ticket from `get_ticket` and its "
    "`notes` document from `read_document`, and nothing else. Look for a step that is missing, "
    "out of order or too large to check, a step no test could show done, and a part of the "
    "ticket's requirements that the plan leaves uncovered. " + _SECOND_READER_FEEDBACK
)

_READ = (
    "Read this ticket's documents as one who did not write them: `requirements`, `spec` and "
    "`uat`, and the `mock` when there is one, each with `read_document`. Look for where they "
    "contradict each other, a requirement no test could hold, and a requirement no acceptance "
    "case covers. Try a counterexample that distinguishes plausible readings of a rule. "
    "Report any mismatch between a worked example and its requirement. "
    "Cite the document and line in your feedback. " + _SECOND_READER_FEEDBACK
)

# The roles a repository adds before its review (`[agents] review_roles`): each runs as its own
# agent with read-only tools, works its checklist and records findings tagged with its rule name.
REVIEW_ROLES = {
    "qa": (
        "As QA, try to break the change: for every acceptance case in `uat` and every "
        "requirement, run the flow the change reaches (its tests, the command or the page), "
        "then the edges the author did not test: empty, one, the largest, a repeat, a failure "
        "of what it calls. Call `get_qa_holdout` and run each private acceptance case as "
        "specified. For private cases, cite the case identifier and observable failure in a "
        "finding while keeping its private steps and inputs in the QA session. Raise each "
        "public-case break as a finding ending [rule: qa-break], with the input that broke it."
    ),
    "security": (
        "As a security auditor, read the diff for input reaching a query, a shell, a path or a "
        "page unescaped; a secret in code, a log or an error; a check of who may act that is "
        "missing or bypassable; and a dependency added without need. Raise each as a finding "
        "ending [rule: security-<kind>], with the line and how it is reached."
    ),
    "tests": (
        "For each requirement, find its named test and check what observable behaviour it asserts. "
        "For new or changed behaviour, check that the test fails on the old implementation. "
        "For behaviour the spec preserves, passing on both revisions is expected. Verify the "
        "assertion would catch a regression, using a temporary copy if needed. If an acceptance "
        "check cannot run, state what remains unverified. Raise a missing test or an assertion "
        "that misses a concrete regression as a finding ending [rule: tests-hollow]. "
        "When the requirement specifies the expected result, tell Build which implementation "
        "or assertion needs correcting. The owner has already decided that behaviour. "
        "Reserve owner questions for conflicting or missing requirements that change the fix. "
        "Report findings only for actionable defects."
    ),
}


_ROLE_RECORD = (
    " Read the ticket with `get_ticket`, its `requirements`, `spec` and `uat` with "
    "`read_document`, and its activity, which holds the board's checks, with `list_activity`. "
    "Inspect the branch diff. "
    + _REVIEW_BASE
    + "Record each finding with `post_note`, one per note, starting with its severity, "
    "[blocker], [major], [minor] or [nit], and citing a requirement id or path:line. "
    "Change no file. Write nothing when you find nothing. The review that follows carries your "
    "findings."
)


def role_notes(roles: list[str]) -> str:
    """What a review is told of the roles that ran before it; empty when none of them is a role.

    Each role is a run of its own before the review (its task in `_TASKS`), whose findings are
    notes in the ticket's activity.
    """
    known = [role for role in roles if role in REVIEW_ROLES]
    if not known:
        return ""
    return (
        f"Before this review, the {', '.join(known)} review ran as runs of their own and "
        "recorded their findings as notes in the ticket's activity. Read them with "
        "`list_activity`: carry each that still holds on this diff into the `review` document as "
        "a finding of yours with its severity, rule and note_id from the activity; leave out one "
        "the diff disproves. When reviewers disagree, resolve it against the requirements and "
        "tests. If two interpretations still change promised behavior, check prior answers and "
        "open questions. Use `ask_question` once with both interpretations, the evidence and "
        "your recommendation. Wait for the decision before submitting a verdict."
    )


def guardrail_note(sensitive_paths: list[str], large_change: int | None) -> str:
    """The repository's guardrails for a review: crossing one the ticket did not ask for returns it.

    Empty when the repository sets none.
    """
    rails = []
    if sensitive_paths:
        rails.append(f"a change to a path matching {', '.join(sensitive_paths)}")
    if large_change is not None:
        rails.append(f"more than {large_change} changed lines")
    if not rails:
        return ""
    return (
        f"The repository's guardrails: {'; '.join(rails)}. When the diff crosses one and the "
        "ticket's requirements do not ask for it, raise a [blocker] finding ending "
        "[rule: guardrail], which sends the change back to Build."
    )


_TASKS = {
    **{role: checklist + _ROLE_RECORD for role, checklist in REVIEW_ROLES.items()},
    "spec": _SPEC,
    "build": _BUILD,
    "review": _REVIEW,
    "critique": _CRITIQUE,
    "read": _READ,
}

# Where the board ships, the run's sandbox reaches no network host: the board pushes the branch.
BOARD_SHIPS = (
    "Do not push or open a pull request: once this run's work is done, the board pushes the "
    "branch and opens its pull request, and this run's part ends there."
)


def built_in_task(stage: str) -> str:
    """The stage's built-in task; build's for a stage that has none."""
    return _TASKS.get(stage, _BUILD)


def stage_instructions(own: str, stage: str) -> str:
    """A stage's task before its placeholders are filled: the repository's `own`, else built in."""
    return own.strip() or built_in_task(stage)


def _plain(pattern: str) -> str:
    return pattern if IDENTIFIER.fullmatch(pattern) else ""


def _test_layout(field: str, fallback: str) -> str:
    patterns = [part for value in field.split(",") if (part := value.strip())]
    if not patterns or not all(_plain(pattern) for pattern in patterns):
        return fallback
    return "the ticket's test path patterns " + ", ".join(f"`{pattern}`" for pattern in patterns)


def fill_task(task: str, ticket_id: str, tests: str, e2e: str) -> str:
    """Replace known task placeholders once, keeping other braces and one-line values.

    The built-in layout instructions follow repository conventions when a ticket supplies no
    valid pattern. The raw `{e2e}` and `{tests}` placeholders retain their glob defaults for
    custom tasks. Only plain patterns can enter the run's instructions outside a fence.
    """
    values = {
        "{id}": one_line(ticket_id),
        "{e2e}": _plain(e2e) or "tests/e2e/*",
        "{tests}": _plain(tests) or "tests/*",
        "{test_layout}": _test_layout(tests, "the repository's existing test layout"),
        "{e2e_layout}": _test_layout(e2e, "the repository's end-to-end test conventions"),
    }
    out: list[str] = []
    at = 0
    while at < len(task):
        found = next((key for key in values if task.startswith(key, at)), None)
        out.append(task[at] if found is None else values[found])
        at += 1 if found is None else len(found)
    return "".join(out)


def plan_first(ticket_id: str, label: str) -> str:
    """What a build task ends with for a ticket labelled `label` that has no plan yet."""
    return (
        f"This ticket {ticket_id} is labelled {label}: before any code, write the plan as a "
        "markdown checklist in the `notes` document with `write_document`, one line `- [ ] item` "
        "for each step, and tick an item (`- [x]`) in the commit that finishes it."
    )


def rules_in_use_note(names: list[str]) -> str:
    """The sentence naming the finding rules already in use, most used first; empty for none."""
    if not names:
        return ""
    return (
        "Rule names already in use, most used first (set the finding's `rule` field, "
        f"reusing one of these when it is the same rule): {', '.join(names)}"
    )


def review_guide_note(base: str, guide: str) -> str:
    """The repository's review guide, as read from the commit `base`, for a review's task."""
    return (
        f"The repository's review guide (on {base}): what matters in review here. "
        f"Apply it:\n{guide}"
    )


def stage_task(  # noqa: PLR0913  # the suffixes one stage's task may take, named
    task: str,
    stage: str,
    *,
    plan: str = "",
    ships: bool = False,
    rules: str = "",
    guide: str = "",
    roles: str = "",
) -> str:
    """The filled `task` with what its stage adds, each only when there is one.

    A build gets its plan-first and ship sentences, a review its rules in use and review guide.
    """
    if stage == "build":
        extras = [plan, BOARD_SHIPS if ships else ""]
    elif stage == "review":
        extras = [rules, guide, roles]
    else:
        extras = []
    return "\n\n".join([task, *(extra for extra in extras if extra)])

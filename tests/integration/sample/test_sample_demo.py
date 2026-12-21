"""The `demo` sample: a board in use, so every page of the web app has something to show.

Expected values come from what the sample files (its titles, questions, sessions) and from the
domain's own rules (a pass review moves nothing, a changes review sends the ticket to Build).
"""

import asyncio
import subprocess
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app_lifespan import IDLE_MODULES
from code_factory.agents.service import AgentService
from code_factory.app import build_services
from code_factory.board.service import BoardService
from code_factory.evals.service import EvalService, LinkedImprovements
from code_factory.factory.service import FactoryService
from code_factory.inbox.service import InboxService
from code_factory.memory.models import MemoryFilter
from code_factory.memory.service import MemoryService
from code_factory.metrics.service import MetricsService
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.config import Settings
from code_factory.platform.db import Base, UnitOfWork, create_engine
from code_factory.platform.module import Resources
from code_factory.platform.services import Services
from code_factory.releases.service import ReleaseService
from code_factory.repositories.service import RepositoryService
from code_factory.runs.service import PermissionService
from code_factory.sample.service import SampleService
from code_factory.sessions.service import SessionService
from code_factory.stages.models import PullView
from code_factory.stages.service import StageService
from code_factory.talk.service import TalkService
from code_factory.team.service import TeamService
from code_factory.ticket_writes.service import TicketWriteService
from code_factory.tickets.models import Column, TicketFilter
from code_factory.tickets.service import TicketService
from isolated_sessions import isolated_sessions

# The tables the demo leaves empty, each with the reason. A table missing from here that is empty
# after the load fails the test, so a page whose source the demo stops filling is noticed.
LEFT_EMPTY = {
    "check_blueprints": "blueprints require opt-in project settings",
    "check_spec_locks": "the demo has no owner-supplied spec proofs",
    "factory_installations": "only named factories register their local state folder",
    "run_previews": "a preview belongs to a run",
    "permission_reviews": "a review is the answer of a reviewer agent, and the demo starts none",
    "agent_context_versions": "written when an agent's context is replaced",
    "agent_model_checks": "written when a connection is probed over the network",
    "board_settings": "the board's own settings; defaults hold",
    "git_providers": "demo checkouts use local fixtures without cloud accounts",
    "project_settings": "the demo reads legacy settings from each fixture checkout",
    "intake_key_grants": "intake keys reach outside services",
    "broker_tokens": "issued to a running agent",
    "check_claims": "remote check runners",
    "check_declines": "remote check runners",
    "check_offers": "remote check runners",
    "check_verify_runs": "verification runs follow a fix round",
    "factory_presence": "published only by a running installation",
    "check_health": "only installations with unresolved check environment failures",
    "check_main_records": "main checks run on the default branch by the follower",
    "delivery_intake": "delivery reads GitHub, which the demo repositories are not on",
    "delivery_atlassian_sites": "the demo uses no external Jira site",
    "delivery_issue_status": "delivery reads GitHub, which the demo repositories are not on",
    "delivery_polls": "delivery reads GitHub, which the demo repositories are not on",
    "eval_judge_days": "the scheduled judge claims a day when it runs",
    "fix_halts": "fix rounds follow failing checks on a run's head",
    "fix_waits": "fix rounds follow failing checks on a run's head",
    "follower_queue_plan": "written by the follower's pass while agents run",
    "git_merge_checks": "written when the board lands a branch",
    "git_trees": "written when the board makes a run's worktree",
    "memory_deliveries": "written when a run's session loads memory",
    "push_failures": "push sends to ntfy or a webhook outside this machine",
    "push_sent": "push sends to ntfy or a webhook outside this machine",
    "push_targets": "push sends to ntfy or a webhook outside this machine",
    "reply_tokens": "reply links are minted for push messages",
    "session_rejects": "a reject is a malformed hook payload",
    "session_run_requests": "a run's telemetry export",
    "talk_news_marks": "news is read by a running agent",
    "team_lease_runs": "a lease run belongs to a run",
    "undo_entries": "written by the owner's edits in the web app",
    "ticket_intake_links": "requires a tracker; the demo uses local ticket links",
    "ticket_mock_files": "mock files are uploaded by an agent's spec run",
}


# Loading the demo takes seconds and every test here only reads it: one load serves the module, on
# a connection of its own whose transaction is rolled back when the module ends.
# The first test's time includes loading the whole demo once for the module: three git
# repositories, eighteen check runs and every page's data. The suite's 30 s guards a single test.
pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.timeout(90)]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def demo_connection(settings: Settings, migrated: None) -> AsyncGenerator[AsyncConnection]:  # noqa: ARG001
    """A connection inside a transaction that is rolled back when the module's tests end."""
    engine = create_engine(settings)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                yield connection
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def demo(
    settings: Settings, demo_connection: AsyncConnection, tmp_path_factory: pytest.TempPathFactory
) -> AsyncGenerator[tuple[Services, dict[str, str]]]:
    """The services as `app.py` wires them, the demo loaded once, its git under a module folder."""
    own = settings.model_copy(update={"state_dir": tmp_path_factory.mktemp("demo") / "state"})
    engine = create_engine(own)
    try:
        uow = UnitOfWork(isolated_sessions(demo_connection))
        services = build_services(Resources(own, engine, uow, BackgroundTasks()), IDLE_MODULES)
        yield services, await services.get(SampleService).load("demo")
    finally:
        await engine.dispose()


@pytest.mark.usefixtures("demo")
async def test_every_table_a_page_reads_holds_rows_and_the_rest_say_why_not(
    demo_connection: AsyncConnection,
) -> None:
    empty = set()
    for table in Base.metadata.sorted_tables:
        if await demo_connection.scalar(select(func.count()).select_from(table)) == 0:
            empty.add(table.name)
    assert empty - set(LEFT_EMPTY) == set(), "filled by no page's source"
    assert set(LEFT_EMPTY) - empty == set(), "listed as empty but filled"


async def test_the_board_holds_tickets_in_every_column_across_three_repositories(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, ids = demo
    tickets = await services.get(TicketService).list(TicketFilter(archived=None))
    by_title = {t.title: t for t in tickets}

    assert {t.repository for t in tickets} == {"shop-api", "web", "infra"}
    assert len(tickets) == len(ids) == 26
    assert by_title["Gift cards"].column is Column.SPEC
    assert by_title["Pay part of an order with a gift card"].column is Column.BUILD
    assert by_title["Issue a gift card code on purchase"].column is Column.REVIEW
    assert by_title["Export orders as CSV"].column is Column.MERGED
    assert by_title["Pay part of an order with a gift card"].blocked_by == [
        ids["Issue a gift card code on purchase"]
    ]
    assert await services.get(BoardService).list_views() == [
        {"name": "High priority", "query": "priority=high"},
        {"name": "Storefront", "query": "repository=web"},
    ]
    assert await services.get(TicketWriteService).column_limits() == {"build": 4}


async def test_a_pass_review_is_passed_and_a_changes_review_is_returned_on_the_reviewed_head(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, ids = demo
    stages = services.get(StageService)
    passed = await stages.review_verdicts(ids["Issue a gift card code on purchase"])
    returned = await stages.review_verdicts(
        ids["Checkout keeps the address after a failed payment"]
    )

    assert [v.outcome for v in passed] == ["passed"]
    assert [v.outcome for v in returned] == ["returned"]
    assert len(passed[0].head) == len(returned[0].head) == 40  # a git commit id


async def test_the_inbox_holds_the_open_questions_the_proposal_and_the_capture(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    sections = await services.get(InboxService).page()
    questions = [item["question"]["text"] for item in sections["questions"]]

    assert sorted(questions) == [
        "Do gift cards expire?",
        "Keep the old staging running until the move is checked?",
        "What may someone with the link do to the wishlist?",
        "Which is spent first when an order has a gift card and a coupon?",
        "Which layout should the export use?",
    ]
    assert sorted(item["memory"]["statement"] for item in sections["memory"]) == [
        "Gift card codes leave out 0, O, 1 and I",
        "Read the shop's timezone from settings, never from the server",
        "Rotate a key by adding the new one before removing the old",
    ]
    assert [item["images"] for item in sections["screens"]] == [["home.png", "product.png"]]
    assert [item["ticket"]["title"] for item in sections["mergeable"]] == [
        "Issue a gift card code on purchase"
    ]
    assert [item["ticket"]["title"] for item in sections["failing"]] == [
        "Rotate the payment provider keys every 90 days"
    ]
    assert [item["ticket"]["title"] for item in sections["idle"]] == [
        "Search ranks in-stock products first"
    ]
    assert sections["diagnoses"]


async def test_sessions_carry_the_transcripts_tokens_and_the_reported_cost(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    sessions = services.get(SessionService)
    usage = await sessions.usage(("demo-checkout-address",))

    # Three messages of (input, output, cache read, cache write) at the sonnet prices per million.
    assert usage["demo-checkout-address"]["output"] == 900 + 1400 + 600
    tokens = ((5200, 900, 42000, 3100), (2100, 1400, 51000, 900), (1800, 600, 53000, 0))
    prices = (3.0, 15.0, 0.3, 3.75)
    cost = sum(n * p for message in tokens for n, p in zip(message, prices, strict=True)) / 1e6
    assert usage["demo-checkout-address"]["cost"] == pytest.approx(cost)


async def test_the_flow_counts_the_merges_of_the_last_week(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    flow = await services.get(MetricsService).flow("7d")

    # Merged 2 and 5 days and a few hours before the load: the coupon fix, the lazy images and
    # the test-first build rule.
    assert sorted(row.title for row in flow.merged) == [
        "Coupons expire at the end of their day in the shop's timezone",
        "Fail the build when a change has no failing test first",
        "Product images load lazily below the fold",
    ]
    assert all(row.from_ == "filed" for row in flow.merged)
    assert all(row.autonomy != "unknown" for row in flow.merged)
    assert flow.columns.review is not None
    assert flow.autonomy.assisted == 1
    assert any(row.title == "Search ranks in-stock products first" for row in flow.stuck)
    assert sum(bool(row.fixes) for row in flow.merged) == 1

    retries = await services.get(MetricsService).recoveries("7d")
    assert retries.total.attempts == 3
    assert retries.total.recovered == 2
    assert retries.total.unsuccessful_runs == 1
    assert retries.by_agent["switched"].recovered == 1
    assert retries.total.median_gap_seconds == 480


async def test_demo_analytics_has_populated_run_cost_review_and_response_sections(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    factory = await services.get(FactoryService).dashboard(None, None)
    response_times = await services.get(TalkService).question_wait(
        datetime.now(UTC) - timedelta(days=7), datetime.now(UTC)
    )

    assert factory.runs.total > 0
    assert {row.key for row in factory.runs.by_state} == {"finished", "failed"}
    assert factory.prs.merged > 0
    assert factory.prs.closed == 1
    assert factory.cost.priced > 0
    assert factory.merged_cost.owner_recorded == factory.merged_cost.priced == 3
    assert factory.merged_cost.median is not None
    assert factory.expensive
    assert {row.role for row in factory.role_notes} == {"qa", "security", "tests"}
    assert sum(row.fixed for row in factory.role_notes) == 1
    assert response_times.answered == 3
    assert response_times.median_seconds == 42 * 60
    assert {step.step for step in await services.get(MetricsService).step_times(25)} == {
        "prepare",
        "static",
        "pytest",
        "web",
    }


async def test_memory_agents_team_and_releases_hold_what_the_demo_filed(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, ids = demo
    entries = await services.get(MemoryService).list(MemoryFilter())
    agents = await services.get(AgentService).list_definitions()
    claims = await services.get(TeamService).list_claims()
    releases = await services.get(ReleaseService).list("shop-api")

    assert sorted((e.repository, str(e.kind), e.statement) for e in entries) == [
        ("infra", "decision", "Staging mirrors production's region and node size"),
        ("shop-api", "decision", "Payments go through the provider's hosted fields only"),
        ("shop-api", "lesson", "Migrations that add a column with a default run in two steps"),
        ("shop-api", "lesson", "Webhook handlers answer before they work"),
        ("shop-api", "rule", "Money is stored in integer cents, never floats"),
        ("shop-api", "rule", "Public endpoints carry a rate limit from their first release"),
        ("web", "lesson", "Count cart items from the server's answer, not the local list"),
        ("web", "rule", "Every form field keeps its value across a failed submit"),
    ]
    assert [(a.name, a.runtime) for a in agents.agents] == [
        ("builder", "claude"),
        ("reviewer", "claude"),
        ("repairer", "codex"),
    ]
    # The Claude agents sign in through the harness: no connection, so no key to be missing.
    assert [(a.name, a.connection) for a in agents.agents] == [
        ("builder", ""),
        ("reviewer", ""),
        ("repairer", "codex"),
    ]
    assert {c.ticket_id for c in claims} == {
        ids["Pay part of an order with a gift card"],
        ids["Search ranks in-stock products first"],
    }
    published = next(r for r in releases if r.version == "1.3.0")
    draft = next(r for r in releases if r.version == "1.4.0")
    assert published.published_at is not None
    assert draft.published_at is None
    # The published release of shop-api names its two released tickets, which leave the board.
    assert sorted(published.tickets) == sorted(
        [ids["Checkout refunds partial orders"], ids["Rate limit the public search endpoint"]]
    )


async def test_benchmarks_compare_two_build_setups_and_one_review_setup(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    now = datetime.now(UTC)
    page = await services.get(EvalService).benchmarks(now - timedelta(days=30), now, 10, None)
    spend = await services.get(EvalService).measurement_spend(now - timedelta(days=30), now)

    # Four tasks, three runs each: the rates are the shares of tasks that passed the first run,
    # every run and any run, counted by hand from the task runs the sample files.
    assert sorted(
        (r.setup.agent, r.kind.value, r.pass_at_1, r.pass_k, r.pass_at_k, r.caught)
        for r in page.items
    ) == [
        ("builder", "build", 0.75, 0.5, 1.0, None),
        ("repairer", "build", 0.5, 0.25, 0.75, None),
        ("reviewer", "review", None, None, None, 0.75),
    ]
    assert spend == pytest.approx(4.8 + 6.1 + 2.4)
    today = await services.get(EvalService).benchmarks(now - timedelta(days=1), now, 10, None)
    assert {row.setup.agent for row in today.items} == {"builder", "repairer"}


async def test_the_failing_pull_request_has_a_repair_round_for_its_head_only(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, ids = demo
    ticket = ids["Rotate the payment provider keys every 90 days"]
    found = await services.get(TicketService).get(ticket)
    root = await services.get(RepositoryService).get(found.repository)
    head = await asyncio.to_thread(
        subprocess.check_output, ["git", "rev-parse", found.branch], cwd=root, text=True
    )
    stages = services.get(StageService)

    assert await stages.round_given(ticket, PullView(head=head.strip()), "ci") is True
    assert await stages.round_given(ticket, PullView(head="0" * 40), "ci") is False
    assert await stages.round_given(ids["Gift cards"], PullView(head=head.strip()), "ci") is False


async def test_a_session_at_work_shows_each_call_with_its_measured_duration(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    answer: Any = await services.get(SessionService).timeline("demo-search-rank")

    # Two reads, an edit and a test run: the first measured read (0.90 s) and the second (0.81 s),
    # the first measured edit (0.33 s) and the first measured command (2.24 s).
    calls = [e for e in answer["entries"] if e["duration_seconds"] is not None]
    assert [e["duration_seconds"] for e in calls] == pytest.approx([0.90, 0.81, 0.33, 2.24])


async def test_the_scorer_failure_on_the_search_session_is_linked_to_the_pull_that_answered_it(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, ids = demo
    answered = ids["Fail the build when a change has no failing test first"]

    improvements = await services.get(LinkedImprovements).newest(10)

    number = answered.removeprefix("CF-")
    assert [(item.url, item.failures) for item in improvements.items] == [
        (f"https://github.com/acme/shop-api/pull/{number}", 1)
    ]


async def test_merges_are_checked_where_the_repository_checks_pass_and_unchecked_where_they_fail(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    flow = await services.get(MetricsService).flow("90d")

    verdicts = {row.title: row.checks.value for row in flow.merged}
    # shop-api's and web's checks command passes and infra's ends in `false`: its two merges
    # (the nightly backups and the backlog alert) are the ones merged on failed checks.
    assert sorted(title for title, verdict in verdicts.items() if verdict != "passed") == [
        "Alert when the queue backlog passes ten minutes",
        "Nightly database backups to object storage",
    ]
    assert verdicts["Alert when the queue backlog passes ten minutes"] == "failed"
    assert verdicts["Coupons expire at the end of their day in the shop's timezone"] == "passed"


async def test_the_team_page_has_each_step_of_this_cycle_from_filing_to_merge(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, _ = demo
    now = await services.get(TeamService).now()
    cycle = {stage.stage: (stage.cycle.count, stage.cycle.median) for stage in now.stages}

    # Three merges, three review tickets and the idle search PR all opened this week.
    assert cycle["first_commit"][0] == 7 + 3
    assert cycle["pull_request"][0] == 7
    assert cycle["merged"][0] == 3
    # The three merges took 7, 24 and 32 hours to open. The four live PRs took 48.
    assert cycle["pull_request"][1] == pytest.approx(48 * 3600)


async def test_the_owner_answered_requests_adopted_a_rule_and_has_one_to_adopt(
    demo: tuple[Services, dict[str, str]],
) -> None:
    services, ids = demo
    permissions = services.get(PermissionService)

    # Five allowed `uv sync` became a rule; five allowed `pnpm install` wait to be adopted; the
    # one forced push was refused, and a refusal never suggests a rule.
    assert await permissions.rules() == ["Bash(uv sync *)"]
    assert await permissions.suggested() == [("Bash(pnpm install *)", 5)]
    assert await permissions.answered_counts() == {
        "Bash(uv sync *)": (5, 5),
        "Bash(pnpm install *)": (5, 5),
        "Bash(git push *)": (0, 1),
    }
    rotated = ids["Rotate the payment provider keys every 90 days"]
    refused = await permissions.decisions("infra", rotated)
    assert [(d.tool, d.decision, d.by) for d in refused] == [("Bash", "deny", "owner")]
    # A request waits only while a served board holds it.
    assert await permissions.pending(datetime.now(UTC)) == []

"""Purpose and example TOML literal for each field in the generated config reference."""

CONFIG_HELP = {
    "checks.command": (
        "Run the repository's tests on the ticket commit.",
        '"uv run --no-sync pytest -q"',
    ),
    "checks.format": (
        "Format files in the sandboxed Build worktree before verification.",
        '"uv run --no-sync ruff format src tests"',
    ),
    "checks.format_check": (
        "Check formatting without rewriting files.",
        '"uv run --no-sync ruff format --check src tests"',
    ),
    "checks.lint": (
        "Run the linter as part of verification.",
        '"uv run --no-sync ruff check src tests"',
    ),
    "checks.typecheck": (
        "Run the type checker before tests.",
        '"uv run --no-sync ty check src"',
    ),
    "checks.coverage": (
        (
            "Check coverage after tests. Collect data first, for example with `coverage run -m "
            "pytest`."
        ),
        '"uv run --no-sync coverage report --fail-under=90"',
    ),
    "checks.fast": (
        "Run a shorter check when fast feedback is requested.",
        '"uv run --no-sync pytest -x -q"',
    ),
    "checks.main": (
        "Verify the default branch, including during repository setup.",
        '"uv run --no-sync pytest -q"',
    ),
    "checks.main_tickets": (
        "Unverified: Default-branch check command for ticket-related work.",
        '"uv run --no-sync pytest tests/tickets"',
    ),
    "checks.timeout": (
        "Set the time limit for a check run in seconds.",
        "600",
    ),
    "checks.container": (
        "Select the image used to run checks in a container.",
        '"ghcr.io/astral-sh/uv:python3.13-bookworm-slim"',
    ),
    "checks.container_engine": (
        "Choose the executable used to run check containers.",
        '"podman"',
    ),
    "checks.container_file": (
        "Build from a file under `.code-factory/`. Choose this or `container`.",
        '".code-factory/checks.Containerfile"',
    ),
    "checks.container_mounts": (
        "Specify extra mounts for the check container.",
        '["~/.cache/uv:/root/.cache/uv"]',
    ),
    "checks.container_slots": (
        "Limit concurrent container checks for this repository.",
        "2",
    ),
    "agents.git_author": (
        "Unverified: Git commit identity in `Name <email>` form.",
        '"Bot <bot@example.com>"',
    ),
    "agents.slots": (
        "Limit concurrent agent work in this repository.",
        "2",
    ),
    "agents.run_timeout": (
        (
            "Set the run limit in seconds when the agent has no `max_seconds` override. Defaults "
            "to 3,600."
        ),
        "3600",
    ),
    "agents.idle_tool_calls": (
        "Unverified: Number of tool calls allowed without progress.",
        "80",
    ),
    "agents.setup_timeout": (
        "Limit the worktree setup command in seconds.",
        "600",
    ),
    "agents.retries": (
        "Unverified: Retry count for failed agent runs.",
        "3",
    ),
    "agents.limit_wait": (
        "Set how many seconds to wait after a rate limit when no reset time is available.",
        "60",
    ),
    "agents.attempts": (
        "Set the number of parallel Build attempts when the ticket has no override.",
        "2",
    ),
    "agents.fix_rounds": (
        "Limit automatic CI and merge conflict repairs per ticket. Defaults to three.",
        "3",
    ),
    "agents.max_iterations": (
        "Unverified: Iteration limit for an agent run.",
        "10",
    ),
    "agents.budget_usd": (
        "Set the default ticket budget in US dollars. A ticket can override it.",
        "2.5",
    ),
    "agents.monthly_budget_usd": (
        "Set the repository's monthly spending limit in US dollars.",
        "40",
    ),
    "agents.ticket_tokens": (
        "Limit cumulative token use across runs on one ticket.",
        "200000",
    ),
    "agents.ticket_seconds": (
        "Limit cumulative run time per ticket in seconds. Overlapping runs count separately.",
        "3600",
    ),
    "agents.ticket_retries": (
        "Limit extra attempts per stage. Zero allows only the initial attempt.",
        "3",
    ),
    "agents.judge_sample": (
        "Unverified: Sample size for automated judging. Requires `monthly_budget_usd`.",
        "2",
    ),
    "agents.judge_share": (
        "Unverified: Fraction of the monthly budget allocated to judging.",
        "0.05",
    ),
    "agents.model": (
        "Unverified: Repository-wide model preference.",
        '"opus"',
    ),
    "agents.runtime": (
        "Unverified: Agent runtime preference.",
        '"claude"',
    ),
    "agents.setup": (
        "Install dependencies or prepare a newly created worktree before checks run.",
        '"uv sync --locked"',
    ),
    "agents.teardown": (
        "Unverified: Cleanup command for a finished worktree.",
        '"python -m coverage erase"',
    ),
    "agents.models": (
        "Unverified: Model preferences keyed by role, for example `brd`.",
        '{ brd = "sonnet" }',
    ),
    "agents.allowed_domains": (
        (
            "List network destinations available during sandboxed setup. An empty list disables "
            "network access."
        ),
        '["pypi.org", "files.pythonhosted.org"]',
    ),
    "agents.acp_command": (
        "Unverified: Command to start an Agent Client Protocol (ACP) agent.",
        '"my-agent --stdio"',
    ),
    "agents.acp_hosts": (
        "Unverified: Host and port pairs for ACP connections.",
        '["models.example.com:443"]',
    ),
    "agents.review": (
        "Run an agent review of the pull request. Enabled by default.",
        "true",
    ),
    "agents.review_other_model": (
        "Require a different model for review from the one used for Build.",
        "true",
    ),
    "agents.escalate": (
        "Change agent selection after a failed attempt to avoid repeating the same choice.",
        "true",
    ),
    "agents.review_rounds": (
        "Limit how often Review can return a ticket to Build. Independent of `fix_rounds`.",
        "3",
    ),
    "agents.project_edit_hooks": (
        "Enable the repository's Claude Code hooks for file edits.",
        "true",
    ),
    "agents.project_commit_hooks": (
        "Enable the repository's Claude Code hooks for commits.",
        "true",
    ),
    "agents.project_guidance": (
        "Choose tracked guidance files to include in agent instructions.",
        '["CLAUDE.md", ".claude/rules/ui-text.md"]',
    ),
    "agents.review_roles": (
        "Specify the perspectives agents should cover during review.",
        '["security", "qa"]',
    ),
    "agents.ship": (
        "Push branches and open pull requests automatically. Set to `false` for a local trial.",
        "false",
    ),
    "agents.fix_feedback": (
        "Unverified: Automatic follow-up changes in response to pull request feedback.",
        "true",
    ),
    "agents.post_review": (
        "Unverified: Publication of review feedback on the pull request.",
        "true",
    ),
    "agents.update_branches": (
        "Unverified: Automatic updates to branches that fall behind their base.",
        "true",
    ),
    "agents.plan_critic": (
        "Ask a separate agent to critique the plan after the first Build run.",
        "true",
    ),
    "agents.spec_reader": (
        "Check requirements, specifications and acceptance cases for inconsistencies before Build.",
        "true",
    ),
    "agents.merge_approval": (
        "Wait for owner approval before merging. Enabled by default.",
        "true",
    ),
    "agents.sensitive_paths": (
        (
            "Require a manual merge for changes matching these path patterns, even with automatic "
            "merging enabled."
        ),
        '["scripts/**"]',
    ),
    "agents.large_change": (
        (
            "Require a manual merge above this many added and deleted lines combined, or if size "
            "is unknown."
        ),
        "400",
    ),
    "agents.permission_approval": (
        "Unverified: Owner approval policy for agent tool requests.",
        "true",
    ),
    "agents.permission_reviewer": (
        (
            "Run this command to evaluate tool permission requests. Unresolved requests go to the "
            "owner."
        ),
        '"scripts/review-permission"',
    ),
    "agents.permission_reviewer_limit": (
        "Cap reviewer approvals per session. A denial hands the session back to the owner.",
        "5",
    ),
    "agents.sandbox": (
        "Keep setup and checks isolated. Formatting requires the sandbox.",
        "true",
    ),
    "agents.stall_tickets": (
        "Unverified: Follow-up tickets for stalled work.",
        "true",
    ),
    "agents.finding_tickets": (
        "Unverified: Follow-up tickets for reported findings.",
        "true",
    ),
    "agents.queue_label": (
        "Unverified: Label identifying work for the queue.",
        '"queue"',
    ),
    "agents.coordinator": (
        "Unverified: Repository-level coordination of agent work.",
        "true",
    ),
    "agents.coordinator_tokens": (
        "Unverified: Token allowance for coordination.",
        "100000",
    ),
    "intake.github_issues": (
        "Import GitHub issues as tickets.",
        "true",
    ),
    "intake.github_label": (
        "Choose the issue label to match when `github_label_required` is enabled.",
        '"code-factory"',
    ),
    "intake.github_label_required": (
        "Restrict GitHub intake to issues carrying `github_label`.",
        "true",
    ),
    "intake.github_waiting_label": (
        "Unverified: Label for GitHub issues waiting on a response.",
        '"waiting"',
    ),
    "intake.linear_label": (
        "Filter incoming Linear issues by label.",
        '"code-factory"',
    ),
    "intake.linear_assigned": (
        "Restrict Linear intake to issues assigned to the connected user.",
        "true",
    ),
    "intake.linear_token_env": (
        (
            "Name the granted environment variable holding the Linear token. Keep the token "
            "itself out of Git."
        ),
        '"CODE_FACTORY_INTAKE_LINEAR"',
    ),
    "intake.linear_url": (
        "Choose the Linear GraphQL endpoint for the intake grant.",
        '"https://api.linear.app/graphql"',
    ),
    "intake.jira_url": (
        "Identify the Jira site covered by the intake grant.",
        '"https://acme.atlassian.net"',
    ),
    "intake.jira_jql": (
        "Select Jira issues to import using a JQL query.",
        '"project = ENG AND labels = code-factory"',
    ),
    "intake.jira_email": (
        "Provide the email address of the Jira account used for authentication.",
        '"bot@acme.example"',
    ),
    "intake.jira_token_env": (
        "Name the granted environment variable holding the Jira API token.",
        '"CODE_FACTORY_INTAKE_JIRA"',
    ),
    "intake.slack_channel": (
        "Choose the Slack channel ID to watch for messages.",
        '"C1"',
    ),
    "intake.slack_reaction": (
        "Select messages for intake by emoji reaction.",
        '"ticket"',
    ),
    "intake.slack_token_env": (
        "Name the granted environment variable holding the Slack token.",
        '"CODE_FACTORY_INTAKE_SLACK"',
    ),
    "intake.slack_url": (
        "Choose the Slack API endpoint for the intake grant.",
        '"https://slack.com/api"',
    ),
    "telemetry.endpoint": (
        "Unverified: Collector address for exported telemetry.",
        '"http://localhost:4317"',
    ),
    "telemetry.protocol": (
        "Unverified: Transport used to send telemetry to the collector.",
        '"grpc"',
    ),
    "tickets.prefix": (
        "Set the leading letters or digits in ticket IDs. Defaults to `CF`.",
        '"CF"',
    ),
    "github.timeout": (
        "Unverified: Time limit for GitHub requests.",
        "60",
    ),
    "github.token_env": (
        "Unverified: Name of the environment variable containing the GitHub token.",
        '"GH_TOKEN"',
    ),
    "github.allowed_hosts": (
        "Unverified: Hostnames intended for GitHub connections.",
        '["github.com"]',
    ),
    "github.review_requests": (
        "Unverified: Number of GitHub review requests.",
        "2",
    ),
    "release.watch_days": (
        "Check releases within this many days of publication. Zero disables monitoring.",
        "0",
    ),
    "release.verify": (
        "Run this command to verify a watched release.",
        '"sh verify.sh"',
    ),
    "memory.propose_repeats": (
        "Unverified: Suggestions for shared memory based on repeated lessons.",
        "true",
    ),
    "merge.unreviewed_lines": (
        "Allow eligible changes up to this many changed lines to skip review.",
        "400",
    ),
    "merge.sensitive": (
        "Exclude matching paths from the small-change review exemption.",
        '["scripts/**"]',
    ),
    "merge.recheck_together": (
        "Unverified: Path patterns for files that need to be rechecked together.",
        '["uv.lock"]',
    ),
    "screens.paths": (
        "Unverified: Changed paths that call for screenshot evidence.",
        '["web/src/**"]',
    ),
    "documents.feature": (
        "Choose the required specification documents for a new feature.",
        '["requirements", "spec", "uat"]',
    ),
    "documents.bug": (
        "Choose the required specification documents for a bug fix.",
        '["requirements", "uat"]',
    ),
    "documents.refactor": (
        "Choose the required specification documents for a refactor.",
        '["requirements", "spec"]',
    ),
    "documents.upgrade": (
        "Choose the required specification documents for an upgrade.",
        '["requirements", "uat"]',
    ),
    "documents.hotfix": (
        "Choose the required specification documents for an urgent fix.",
        '["requirements"]',
    ),
    "documents.docs": (
        "Choose the required specification documents for a documentation change.",
        '["requirements"]',
    ),
    "forge.draft": (
        "Open new pull requests as drafts.",
        "true",
    ),
    "forge.branch_prefix": (
        "Prepend this text to generated branch names.",
        '"factory"',
    ),
    "forge.kind": (
        "Unverified: Hosting provider for the repository.",
        '"github"',
    ),
    "preview.command": (
        "Start the preview server in the ticket's worktree.",
        '"uv run --no-sync uvicorn app:app"',
    ),
    "preview.idle_seconds": (
        "Stop the preview after this many seconds of inactivity.",
        "900",
    ),
    "blueprints.profile": (
        "Select the workflow for matching tickets.",
        '"bug-fix"',
    ),
    "blueprints.label": (
        "Apply this workflow to bug tickets carrying this label.",
        '"ui"',
    ),
    "blueprints.regression": (
        "Run the regression check with the selected test cases appended as arguments.",
        '"/opt/verify/bin/python /opt/verify/gate_spec_lock.py candidate"',
    ),
    "recurring.title": (
        "Give each scheduled ticket this title.",
        '"Dependency review"',
    ),
    "recurring.every": (
        "Set how often to create a ticket.",
        '"week"',
    ),
    "recurring.type": (
        "Choose the type of ticket created on each schedule.",
        '"upgrade"',
    ),
    "recurring.description": (
        "Supply the instructions for each new ticket.",
        '"Review the week\'s dependency updates"',
    ),
    "recurring.labels": (
        "Assign labels to each scheduled ticket.",
        '"quality"',
    ),
    "recurring.budget_usd": (
        "Set the budget in US dollars for each ticket created by this schedule.",
        "3",
    ),
    "automations.name": (
        "Unverified: Identify the automation that creates the ticket.",
        '"nightly"',
    ),
    "automations.every": (
        ("Unverified: Schedule ticket creation at this interval. Choose either `every` or `on`."),
        '"day"',
    ),
    "automations.on": (
        (
            "Unverified: Trigger ticket creation when default-branch checks fail. Omit "
            "`every` for this trigger."
        ),
        '"main_checks_failed"',
    ),
    "automations.title": (
        "Unverified: Set the title of the generated ticket.",
        '"Nightly sweep"',
    ),
    "automations.body": (
        "Unverified: Write ticket instructions inline. Omit this when using `template`.",
        '"Sweep the board."',
    ),
    "automations.template": (
        ("Unverified: Read the ticket body from a file in the repository instead of using `body`."),
        '".code-factory/templates/main.md"',
    ),
    "automations.type": (
        "Unverified: Choose the type of the generated ticket.",
        '"docs"',
    ),
    "automations.labels": (
        "Unverified: Assign labels to tickets created by this automation.",
        '"ops"',
    ),
    "automations.start": (
        "Unverified: Request an automatic start for the new ticket.",
        "true",
    ),
    "scorers.name": (
        "Identify this scorer in results and follow-up tickets.",
        '"tested"',
    ),
    "scorers.question": (
        "Ask a yes-or-no question about each sampled session.",
        '"Did the run add a test first?"',
    ),
    "scorers.stage": (
        "Select the workflow stage whose sessions should be scored.",
        '"build"',
    ),
    "scorers.sample": (
        "Specify the fraction of sessions to sample.",
        "0.5",
    ),
    "scorers.threshold": (
        "File a follow-up ticket after this many distinct sessions receive a negative answer.",
        "3",
    ),
}

"""Purpose and example TOML literal for each field in the generated config reference."""

from code_factory.settings.rules.agent_config_help import AGENT_CONFIG_HELP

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
    "checks.node_heap_mib": (
        (
            "Limit V8 old space per Node process in check commands (MiB). "
            "This does not cap total memory or worker count."
        ),
        "1536",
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
    **AGENT_CONFIG_HELP,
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

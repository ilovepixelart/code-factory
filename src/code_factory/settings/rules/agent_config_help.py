"""Agent settings and TOML examples for the repository configuration reference."""

AGENT_CONFIG_HELP = {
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
}

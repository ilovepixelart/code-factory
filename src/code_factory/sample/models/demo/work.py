"""The `demo` sample's agent work: sessions with their measured timings, prices and benchmarks.

Plain data, as `demo/__init__.py` says.
"""

from code_factory.sample.models.demo.tickets import DemoSession

_ISSUE_PY = "src/gift_cards/issue.py"
_ADDRESS_TS = "src/checkout/address.ts"
_STAGING_MOVE = "Move staging to the new cluster"
_CHECKOUT_ADDRESS = "Checkout keeps the address after a failed payment"
_GIFT_CARD_CODE = "Issue a gift card code on purchase"
_ADDRESS_TEST = "tests/checkout/address.test.ts"
_CHECKOUT_TESTS = "pnpm test checkout"
_GIFT_CARD_TESTS = "uv run pytest tests/gift_cards"
_STAGING_YML = "deploy/staging.yml"
_RANK_PY = "src/search/rank.py"

_CHECKOUT_SESSION = DemoSession(
    session_id="demo-checkout-address",
    ticket=_CHECKOUT_ADDRESS,
    prompt="Keep the checkout address when a payment is declined",
    tools=(
        ("Read", _ADDRESS_TS),
        ("Read", _ADDRESS_TEST),
        ("Edit", _ADDRESS_TEST),
        ("Bash", _CHECKOUT_TESTS),
        ("Edit", _ADDRESS_TS),
        ("Bash", _CHECKOUT_TESTS),
    ),
    ended_hours_ago=19,
    messages=((5200, 900, 42000, 3100), (2100, 1400, 51000, 900), (1800, 600, 53000, 0)),
)

DEMO_SESSIONS: tuple[DemoSession, ...] = (
    _CHECKOUT_SESSION,
    DemoSession(
        session_id="demo-gift-card-issue",
        ticket=_GIFT_CARD_CODE,
        prompt="Issue a gift card code once the payment settles",
        tools=(
            ("Read", _ISSUE_PY),
            ("Grep", "secrets"),
            ("Write", "tests/gift_cards/test_issue.py"),
            ("Bash", _GIFT_CARD_TESTS),
            ("Write", _ISSUE_PY),
            ("Bash", _GIFT_CARD_TESTS),
            ("Bash", "uv run ruff check src/gift_cards"),
        ),
        ended_hours_ago=22,
        messages=((6100, 2300, 38000, 4200), (2400, 1900, 47000, 600)),
    ),
    DemoSession(
        session_id="demo-gift-card-redeem",
        ticket="Pay part of an order with a gift card",
        prompt="Spend the gift card first, then the card on file",
        tools=(
            ("Read", "src/gift_cards/redeem.py"),
            ("Grep", "balance"),
            ("Write", "tests/gift_cards/test_redeem.py"),
            ("Bash", _GIFT_CARD_TESTS),
        ),
        messages=((4300, 800, 22000, 2900),),
        ended=False,
    ),
    DemoSession(
        session_id="demo-staging-move",
        ticket=_STAGING_MOVE,
        prompt=_STAGING_MOVE,
        tools=(
            ("Read", _STAGING_YML),
            ("Bash", "kubectl get nodes"),
            ("Edit", _STAGING_YML),
        ),
        ended_hours_ago=26,
        messages=((3900, 700, 18000, 2500), (1500, 500, 21000, 0)),
        model="claude-haiku-5-5",
    ),
    DemoSession(
        session_id="demo-search-rank",
        ticket="Search ranks in-stock products first",
        prompt="Rank in-stock products above the rest",
        tools=(
            ("Read", _RANK_PY),
            ("Read", "tests/search/test_rank.py"),
            ("Edit", _RANK_PY),
            ("Bash", "uv run pytest tests/search"),
        ),
        messages=((5000, 1600, 30000, 3300),),
        ended=False,
    ),
)

# Dollars per million tokens: input, output, cache read, cache write. The runtime reports the cost
# of a session from these, as its own `cost-state` record does.
DEMO_PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-sonnet-5-5": (3.0, 15.0, 0.3, 3.75),
    "claude-opus-5-5": (15.0, 75.0, 1.5, 18.75),
    "claude-haiku-5-5": (1.0, 5.0, 0.1, 1.25),
}

# Benchmarks: (set, agent, runtime, model, hours ago, cost, tokens, task runs by task). A build
# task run is whether it passed; four tasks, three runs each. The review set's runs are escapes
# (whether the defect was caught) and clean changes (how many blocking findings it invented).
DEMO_BUILD_BENCHMARKS: tuple[
    tuple[str, str, str, str, int, float, int, dict[str, tuple[bool, ...]]], ...
] = (
    (
        "checkout-regressions",
        "builder",
        "claude",
        "claude-sonnet-5-5",
        12,
        4.8,
        1_240_000,
        {
            "refund-partial-order": (True, True, True),
            "coupon-timezone": (True, True, True),
            "invoice-sequence": (True, False, True),
            "webhook-backoff": (False, True, False),
        },
    ),
    (
        "checkout-regressions",
        "repairer",
        "codex",
        "gpt-6.2-sol",
        10,
        6.1,
        1_610_000,
        {
            "refund-partial-order": (True, True, True),
            "coupon-timezone": (True, True, False),
            "invoice-sequence": (False, True, True),
            "webhook-backoff": (False, False, False),
        },
    ),
)
DEMO_REVIEW_BENCHMARK: tuple[str, str, str, str, int, float, int, dict[str, bool], dict[str, int]]
DEMO_REVIEW_BENCHMARK = (
    "review-escapes",
    "reviewer",
    "claude",
    "claude-opus-5-5",
    48,
    2.4,
    520_000,
    {
        "float-total": True,
        "missing-rate-limit": True,
        "unescaped-search-term": True,
        "stale-cart-count": False,
    },
    {"rename-only": 0, "add-index": 1},
)

# Seconds measured on two agent runs of the search and gift card tickets against a scratch
# repository (2026-12-09): from the session's start to its prompt, from the last result to the
# stop, from the stop to the end, and per kind of call (think before it, the call itself) in the
# order they happened. A session's calls take their kind's pairs in turn.
DEMO_PROMPT_AFTER_S = 3.44
DEMO_STOP_AFTER_S = 2.59
DEMO_END_AFTER_S = 4.49
DEMO_TIMINGS: dict[str, tuple[tuple[float, float], ...]] = {
    "read": ((2.02, 0.90), (0.58, 0.81)),
    "write": ((3.23, 0.33), (2.70, 0.30)),
    "bash": ((0.60, 2.24), (0.59, 0.54), (2.75, 4.54), (4.54, 0.81), (2.61, 0.84)),
}

# The scorer failure an improvement answered: (session id, title of the ticket whose pull did).
DEMO_IMPROVEMENT = ("demo-search-rank", "Fail the build when a change has no failing test first")

# Shell commands the owner answered, each on the build run of a ticket in Review: (ticket title,
# command, allowed). Five answers of one kind, all allowed, make the kind a rule to adopt.
_WEB = "Checkout keeps the address after a failed payment"
_API = "Issue a gift card code on purchase"
DEMO_ANSWERED: tuple[tuple[str, str, bool], ...] = (
    (_API, "uv sync --locked", True),
    (_API, "uv sync", True),
    (_API, "uv sync --frozen", True),
    (_API, "uv sync --all-groups", True),
    (_API, "uv sync --no-dev", True),
    (_WEB, "pnpm install --frozen-lockfile", True),
    (_WEB, "pnpm install", True),
    (_WEB, "pnpm install --offline", True),
    (_WEB, "pnpm install --prefer-offline", True),
    (_WEB, "pnpm install --ignore-scripts", True),
    ("Rotate the payment provider keys every 90 days", "git push --force origin main", False),
)
# The kind the owner adopted as a standing rule; the other allowed kind stays a suggestion.
DEMO_RULE = "Bash(uv sync *)"
# What the repair run asks the owner while the demo is served, one at a time, in turn. None is
# of the adopted kind, which a rule would answer before the owner sees it.
DEMO_WAITING = (
    "sh ops/rotate_keys.sh --dry-run",
    "gh run rerun --failed",
    "curl -sS https://status.payments.example/health",
)

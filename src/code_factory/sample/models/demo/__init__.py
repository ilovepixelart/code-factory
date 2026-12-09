"""The `demo` sample: a board in use, so every page has something to show.

Plain data. Each record goes through its module's own model and service when it is loaded, so a
value a model or a rule refuses fails the load rather than reaching a page.
"""

from code_factory.sample.models.demo.records import (
    DEMO_AGENTS,
    DEMO_ANSWERS,
    DEMO_CHECKS,
    DEMO_COMMENTS,
    DEMO_CONNECTIONS,
    DEMO_DOCUMENTS,
    DEMO_MEMORY,
    DEMO_PROPOSALS,
    DEMO_PULL_SIZES,
    DEMO_QUESTIONS,
    DEMO_RELEASES,
    DEMO_REPAIR,
    DEMO_REVIEWS,
    DEMO_SCORER,
)
from code_factory.sample.models.demo.tickets import (
    DEMO_REPOSITORIES,
    DEMO_TICKETS,
    DemoSession,
    DemoTicket,
    Stage,
)
from code_factory.sample.models.demo.work import (
    DEMO_ANSWERED,
    DEMO_BUILD_BENCHMARKS,
    DEMO_END_AFTER_S,
    DEMO_IMPROVEMENT,
    DEMO_PRICES,
    DEMO_PROMPT_AFTER_S,
    DEMO_REVIEW_BENCHMARK,
    DEMO_RULE,
    DEMO_SESSIONS,
    DEMO_STOP_AFTER_S,
    DEMO_TIMINGS,
    DEMO_WAITING,
)

__all__ = [
    "DEMO_AGENTS",
    "DEMO_ANSWERED",
    "DEMO_ANSWERS",
    "DEMO_BUILD_BENCHMARKS",
    "DEMO_CHECKS",
    "DEMO_COMMENTS",
    "DEMO_CONNECTIONS",
    "DEMO_DOCUMENTS",
    "DEMO_END_AFTER_S",
    "DEMO_IMPROVEMENT",
    "DEMO_MEMORY",
    "DEMO_PRICES",
    "DEMO_PROMPT_AFTER_S",
    "DEMO_PROPOSALS",
    "DEMO_PULL_SIZES",
    "DEMO_QUESTIONS",
    "DEMO_RELEASES",
    "DEMO_REPAIR",
    "DEMO_REPOSITORIES",
    "DEMO_REVIEWS",
    "DEMO_REVIEW_BENCHMARK",
    "DEMO_RULE",
    "DEMO_SCORER",
    "DEMO_SESSIONS",
    "DEMO_STOP_AFTER_S",
    "DEMO_TICKETS",
    "DEMO_TIMINGS",
    "DEMO_WAITING",
    "DemoSession",
    "DemoTicket",
    "Stage",
]

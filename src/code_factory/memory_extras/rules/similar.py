"""Whether a new ticket's title looks like an open ticket's, and the question that asks."""

import re

from code_factory.memory_extras.models import Choice, DuplicateQuestion

LETTERS = 4
SHARED = 3
SHARE = 0.6
_WORDS = re.compile(r"[^\W_]+")


def title_words(title: str) -> set[str]:
    """The distinct words counted when comparing titles or statements."""
    return {word.lower() for word in _WORDS.findall(title) if len(word) >= LETTERS}


def alike(one: str, other: str) -> bool:
    """Whether two titles share at least 3 words of 4 or more letters and 60% of their words."""
    return alike_words(title_words(one), title_words(other))


def alike_words(first: set[str], second: set[str]) -> bool:
    """Apply the similarity thresholds to two precomputed word sets."""
    shared = len(first & second)
    return shared >= SHARED and shared / (len(first) + len(second) - shared) >= SHARE


def duplicate_questions(title: str, open_tickets: list[tuple[str, str]]) -> list[DuplicateQuestion]:
    """A question for each open ticket (`id`, `title`) the new title is alike."""
    return [
        DuplicateQuestion(
            ticket_id=ticket_id,
            text=f"Is this the same change as {ticket_id} ({other})?",
            choices=(
                Choice(
                    text=f"Merge into {ticket_id}",
                    recommended=True,
                    reason="the titles share most of their words",
                ),
                Choice(text="Keep both", recommended=False, reason="they are different changes"),
            ),
        )
        for ticket_id, other in open_tickets
        if alike(title, other)
    ]

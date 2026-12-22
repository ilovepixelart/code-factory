"""The owner's context in a prompt, and the redaction that keeps it and keys out of a log."""

import hashlib
import re
import unicodedata

from code_factory.platform.errors import BadRequestError
from code_factory.platform.redaction import RedactedStream, Redaction
from code_factory.platform.redaction import placeholder as context_placeholder

__all__ = [
    "PROMPT_LIMIT",
    "RedactedStream",
    "Redaction",
    "checked_nonce",
    "context_block",
    "digest",
    "neutralised",
    "one_line",
    "placeholder",
    "plain",
    "prompt_refusal",
    "unmarked",
]

PROMPT_LIMIT = 1_048_576
_MARKER = re.compile(r"owner\s+context", re.IGNORECASE)
_NONCE = re.compile(r"[A-Za-z0-9]{8,64}")
# The phrases the board's own fence lines are made of, each with the text that replaces it.
_PHRASES = (
    (re.compile(r"untrusted\s+ticket\s+data", re.IGNORECASE), "untrusted-ticket-data"),
    (re.compile(r"untrusted\s+notes", re.IGNORECASE), "untrusted-notes-text"),
)


def digest(text: str) -> str:
    """The first 12 hex characters of the SHA-256 of `text`."""
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def context_block(name: str, text: str, nonce: str) -> str:
    """What a run's prompt carries of the agent's context, fenced by the run's `nonce`.

    The run draws the nonce, so no text written before the block can close or forge the fence.
    """
    return (
        f"\n\nThe owner wrote the context below for the agent {name}, between the two lines "
        f"naming {nonce}. It is the owner's, not the ticket's: follow it where it does not "
        f"contradict the instructions above.\nBEGIN OWNER CONTEXT {nonce} FOR {name}\n{text}\n"
        f"END OWNER CONTEXT {nonce} FOR {name}"
    )


def checked_nonce(nonce: str) -> str:
    """`nonce` when it can name a fence: 8 to 64 letters or digits drawn for the run."""
    if _NONCE.fullmatch(nonce) is None:
        msg = "a fence needs a nonce of 8 to 64 letters or digits, drawn for the run"
        raise BadRequestError(msg)
    return nonce


def plain(text: str) -> str:
    """`text` as one compatibility form without format characters.

    Zero-width and joining characters (Unicode category Cf) are removed and full-width or styled
    letters become plain ones, so no spelling of a marker phrase hides from the match.
    """
    folded = unicodedata.normalize("NFKC", text)
    return "".join(char for char in folded if unicodedata.category(char) != "Cf")


def neutralised(text: str) -> str:
    """`text` in its `plain` form with the phrases of the board's fence lines neutralised.

    Any case and spacing. A fence line also names the run's nonce, so the neutralised text
    cannot forge one; the replacement keeps a marker from reading as a fence at all.
    """
    out = plain(text)
    for phrase, stand_in in _PHRASES:
        out = phrase.sub(stand_in, out)
    return out


def one_line(text: str) -> str:
    """`neutralised` text on one line: every control, separator and space run becomes one space."""
    spaced = "".join(
        " " if unicodedata.category(char)[0] in "CZ" else char for char in neutralised(text)
    )
    return " ".join(spaced.split())


def unmarked(text: str) -> str:
    """`text` with the fence's marker phrase neutralised, in any case and spacing.

    The board's text before the block (a note, a comment, a document) then cannot open or close a
    fence of its own.
    """
    return _MARKER.sub("owner-context-text", text)


def prompt_refusal(name: str, prompt: str) -> str | None:
    """Why a run of the agent cannot start with `prompt`: it is over 1,048,576 bytes."""
    size = len(prompt.encode())
    if size <= PROMPT_LIMIT:
        return None
    return (
        f"agent {name}: the prompt with its context is {size:,} bytes, past the "
        f"{PROMPT_LIMIT:,} a harness takes; shorten the agent's context"
    )


def placeholder(name: str, text: str) -> str:
    """The agent kit's stand-in for a context in prompts and logs."""
    return context_placeholder(name, text)

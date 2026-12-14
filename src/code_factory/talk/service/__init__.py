"""The talk module's public API."""

from code_factory.talk.rules import relevant, reply_gap
from code_factory.talk.service.talk import TalkService

__all__ = ["TalkService", "relevant", "reply_gap"]

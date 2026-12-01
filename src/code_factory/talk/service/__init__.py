"""The talk module's public API."""

from code_factory.talk.rules import reply_gap
from code_factory.talk.service.talk import TalkService

__all__ = ["TalkService", "reply_gap"]

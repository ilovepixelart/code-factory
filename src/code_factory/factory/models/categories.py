"""Categories for Factory runs and pull requests."""

from enum import StrEnum


class PullState(StrEnum):
    """Where a pull request stands on its host."""

    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class AutonomyClass(StrEnum):
    """Whether a merged pull request got a human code push."""

    AUTONOMOUS = "autonomous"
    ASSISTED = "assisted"
    UNKNOWN = "unknown"


class Component(StrEnum):
    """Which part of the work a run's cost belongs to."""

    SPEC = "spec"
    BUILD = "build"
    REVIEW = "review"
    OTHER = "other"


class Size(StrEnum):
    """A pull request's size by changed lines."""

    S = "S"
    M = "M"
    L = "L"
    XL = "XL"
    UNKNOWN = "unknown"

"""The claim on a ticket: who holds it, and how long without a heartbeat."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from code_factory.team.models import Lease, TeamRun

LEASE_SECONDS = 60.0


class ClaimHeld(Exception):  # noqa: N818  # a sentence for the person, not an error name
    """The ticket's claim holds; `str(error)` says who holds it."""


class LeaseRuns:
    """Run activity indexed once for the leases in one snapshot."""

    def __init__(self, runs: Sequence[TeamRun]) -> None:
        self._recorded: set[str] = set()
        self._active: set[str] = set()
        for run in runs:
            self._recorded.add(run.id)
            if run.active:
                self._active.add(run.id)

    def active(self, lease: Lease) -> bool:
        """Whether any run attached to the lease is active."""
        return not self._active.isdisjoint(lease.runs)

    def fresh_without_run(self, lease: Lease, now: float) -> bool:
        """Whether the heartbeat covers a lease with no recorded run."""
        return now - lease.beat_at < LEASE_SECONDS and self._recorded.isdisjoint(lease.runs)

    def holds(self, lease: Lease, now: float) -> bool:
        """Whether the lease still reserves its ticket."""
        return self.active(lease) or self.fresh_without_run(lease, now)


def holds(lease: Lease, runs: Sequence[TeamRun], now: float) -> bool:
    """Whether the claim holds: a run of it is active, or none is recorded and its beat is fresh."""
    return LeaseRuns(runs).holds(lease, now)


def who(agent: str) -> str:
    """How the board names an agent: its name, or `the default agent` when empty."""
    return agent or "the default agent"


def claim(
    leases: Mapping[str, Lease], key: str, agent: str, runs: Sequence[TeamRun], now: float
) -> Lease:
    """A new claim of the ticket `key` for `agent`; `ClaimHeld` while its claim holds."""
    held = leases.get(key)
    if held is not None and holds(held, runs, now):
        msg = f"{who(held.agent)} holds this ticket"
        raise ClaimHeld(msg)
    return Lease(agent=agent, runs=(), claimed_at=now, beat_at=now)


def kept(leases: Mapping[str, Lease], runs: Sequence[TeamRun], now: float) -> dict[str, Lease]:
    """The claims that hold, each beaten to `now` while one of its runs is active."""
    result: dict[str, Lease] = {}
    history = LeaseRuns(runs)
    for key, lease in leases.items():
        if history.active(lease):
            result[key] = replace(lease, beat_at=now)
        elif history.fresh_without_run(lease, now):
            result[key] = lease
    return result


def busy(
    leases: Mapping[str, Lease], runs: Sequence[TeamRun], now: float, *, factory_id: str = ""
) -> dict[str, str]:
    """The defined agents whose claim holds, each to the key of its ticket."""
    history = LeaseRuns(runs)
    return {
        lease.agent: key
        for key, lease in leases.items()
        if lease.factory_id == factory_id and lease.agent and history.holds(lease, now)
    }

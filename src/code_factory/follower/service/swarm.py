"""Publish installation capabilities and withhold automatic work from unhealthy peers."""

import asyncio
import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from code_factory import __version__
from code_factory.agents.service import AgentService
from code_factory.checks.service import CheckService
from code_factory.follower.repository import PresenceRepository, QueueRepository
from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork
from code_factory.platform.db.capacity import ConnectionCapacity, read_capacity
from code_factory.platform.db.schema import EXPECTED_REVISION
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.service import RunService
from code_factory.settings.models import ships
from code_factory.settings.service import SettingsService

if TYPE_CHECKING:
    from code_factory.checks.models import MainRecord

logger = logging.getLogger(__name__)
REPORT_INTERVAL = 30
STALE_AFTER = 120


class Checkout(BaseModel):
    """Only fingerprints and tool names leave the host."""

    name: str
    commit: str = ""
    revision: str = ""
    lockfile: str = ""
    sandbox: bool = True
    publishes: bool | None = None
    gates: list[str] = []
    main_status: str = "Unverified"
    environment_failed: bool = False
    dependencies: str = "Not verified"
    check_revision: str = Field(default="", exclude=True)
    slots: int = 1
    budget: float | None = None
    tools: list[str] = []
    blockers: list[str] = []

    def record(self, result: MainRecord | None, factory_id: str) -> None:
        """Only a matching default branch and check configuration can verify this checkout."""
        if not result or result.commit != self.commit or result.factory_id != factory_id:
            return
        if not result.config_revision or result.config_revision != self.check_revision:
            self.dependencies = "Current check settings unverified"
            return
        self.dependencies = "Main check recorded"
        self.main_status = "Failed" if result.failed else "Passed"


class Capability(BaseModel):
    """The last complete scan, with no credentials, arguments or host paths."""

    version: str
    schema_revision: str
    connection_limit: int
    repositories: list[Checkout]
    agents: list[str]
    unavailable_agents: list[str] = []
    missing_credentials: list[str] = []
    runtimes: list[str] = []
    slots: int | None


class Machine(Capability):
    """A report with live occupancy and database time."""

    name: str
    last_seen: datetime
    online: bool
    compatible: bool = True
    running: list[str] = []
    waiting: list[str] = []
    cost: float = 0


class Swarm(BaseModel):
    """One point-in-time view of shared dispatch."""

    local: str
    machines: list[Machine]
    connection_limit: int
    headroom: int
    reserved: int
    clients: int
    unknown: int


def _lockfile(root: Path) -> str:
    digest = hashlib.sha256()
    found = False
    for name in (
        "pnpm-lock.yaml",
        "package-lock.json",
        "yarn.lock",
        "uv.lock",
        "poetry.lock",
        "Cargo.lock",
        "go.sum",
    ):
        path = root / name
        if path.is_file() and not path.is_symlink():
            found = True
            digest.update(name.encode())
            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest() if found else ""


def _online_inputs(
    machines: list[Machine],
) -> tuple[dict[str, set[str]], set[str], dict[tuple[str, str], set[str]]]:
    """Compare only live installations. An offline peer must not veto new work."""
    revisions: dict[str, set[str]] = {}
    incompatible: set[str] = set()
    locks: dict[tuple[str, str], set[str]] = {}
    for machine in machines:
        if not machine.online:
            continue
        for repo in machine.repositories:
            if machine.schema_revision != EXPECTED_REVISION or machine.version != __version__:
                incompatible.add(repo.name)
            if repo.revision:
                revisions.setdefault(repo.name, set()).add(repo.revision)
                locks.setdefault((repo.name, repo.commit), set()).add(repo.lockfile)
    return revisions, incompatible, locks


def mark_drift(machines: list[Machine]) -> None:
    """Annotate each checkout with disagreements among its online peers."""
    revisions, incompatible, locks = _online_inputs(machines)
    for machine in machines:
        machine.compatible = (
            machine.schema_revision == EXPECTED_REVISION and machine.version == __version__
        )
        for repo in machine.repositories:
            if not machine.compatible:
                repo.blockers.append("Incompatible Factory version")
            elif repo.name in incompatible:
                repo.blockers.append("Incompatible Factory version on a peer")
            if len(revisions.get(repo.name, ())) > 1:
                repo.blockers.append("Repository settings differ between machines")
            if len(locks.get((repo.name, repo.commit), ())) > 1:
                repo.blockers.append("Dependency locks differ for the same commit")


def mark_capacity(machines: list[Machine], capacity: ConnectionCapacity) -> None:
    """Keep at least one ordinary slot for recovery and interactive control."""
    limits = sum(m.connection_limit for m in machines if m.online)
    if limits >= capacity.maximum - capacity.reserved:
        reason = "Combined Factory pools exceed the safe PostgreSQL connection budget"
    elif capacity.headroom <= 1:
        reason = "Waiting for PostgreSQL connection headroom"
    else:
        return
    for machine in machines:
        if machine.online:
            for repo in machine.repositories:
                repo.blockers.append(reason)


class SwarmService:
    """The board's live capability report and dispatch eligibility."""

    def __init__(self, services: Services, uow: UnitOfWork, settings: Settings) -> None:
        self._services = services
        self._uow = uow
        self._settings = settings

    async def _checkout(self, name: str, root: Path) -> Checkout:
        checkout = Checkout(name=name)
        try:
            config = await self._services.get(SettingsService).load(root)
            agents = config.agents
            checkout.publishes = ships(agents)
            checks = config.checks
            if checks is not None:
                if checks.fast is not None:
                    checkout.gates.append("Quick")
                if any(
                    (
                        checks.command,
                        checks.format_check,
                        checks.lint,
                        checks.typecheck,
                        checks.coverage,
                    )
                ):
                    checkout.gates.append("Ticket")
                if checks.main is not None:
                    checkout.gates.append("Main")
            if agents is not None:
                checkout.slots = agents.slots or 1
                checkout.sandbox = agents.sandbox is not False
                checkout.budget = agents.monthly_budget_usd
            checkout.revision = hashlib.sha256(
                json.dumps(
                    config.model_dump(
                        mode="json",
                        include={"checks", "agents"},
                        exclude={"agents": {"git_author", "slots"}},
                        exclude_none=True,
                    ),
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            checkout.lockfile = await asyncio.to_thread(_lockfile, root)
            tip, tools, checkout.check_revision = await self._services.get(CheckService).readiness(
                name, config
            )
            checkout.commit = tip or ""
            if not checkout.commit:
                checkout.blockers.append("Default branch is unavailable")
            checkout.tools = list(tools.found)
            checkout.blockers.extend(f"Missing {tool}" for tool in tools.missing)
        except CodeFactoryError, OSError:
            checkout.blockers.append("Checkout or settings unavailable")
        return checkout

    async def local_report(self) -> Capability:
        """Run host probes outside database transactions."""
        repos = await self._services.get(RepositoryService).list()
        roster = await self._services.get(AgentService).list_definitions()
        installed = await AgentService.local_harnesses(self._settings.state_dir)
        agents = [a for a in roster.agents if a.paused_at is None]
        ready = (
            await self._services.get(AgentService).ready_connections()
            if any(a.connection for a in agents)
            else set()
        )
        missing = [a.name for a in agents if a.connection and a.connection not in ready]
        failed = {name for name, check in roster.checks.items() if not check.passed}
        failed.update(missing)
        failed.update(a.name for a in agents if not installed.get(a.runtime, False))
        settings = self._settings
        config = await self._services.get(SettingsService).board_settings()
        checks = self._services.get(CheckService)
        issues = await checks.machine_incidents()
        results = {r.repository: r for r in await checks.main_records()}
        checkouts = [await self._checkout(repo.name, Path(repo.path)) for repo in repos]
        for checkout in checkouts:
            checkout.record(results.get(checkout.name), settings.factory_id)
            if checkout.name in issues:
                checkout.environment_failed = True
                checkout.dependencies = "Check environment failed"

        return Capability(
            version=__version__,
            schema_revision=EXPECTED_REVISION,
            connection_limit=settings.db_pool_size
            + settings.db_max_overflow
            + int(bool(settings.factory_id)),
            slots=config.agent_slots,
            repositories=checkouts,
            agents=[f"{a.name} ({a.runtime})" for a in agents if a.name not in failed],
            runtimes=[name for name in roster.runtimes if installed.get(name, False)]
            if not roster.agents
            else sorted({a.runtime for a in agents if a.name not in failed}),
            missing_credentials=missing,
            unavailable_agents=[
                a.name for a in roster.agents if a.paused_at is not None or a.name in failed
            ],
        )

    async def publish(self) -> None:
        """Only named installations share capability snapshots in the database."""
        report = await self.local_report()
        async with self._uow() as session:
            await PresenceRepository(session).publish(
                self._settings.factory_id, report.model_dump_json()
            )

    async def monitor(self) -> None:
        """Do not turn a transient database disconnect into a permanently missing heartbeat."""
        if not self._settings.factory_id:
            return
        while True:
            try:
                async with asyncio.timeout(60):
                    await self.publish()
            except Exception:
                logger.exception("Factory readiness scan failed")
            await asyncio.sleep(REPORT_INTERVAL)

    async def _snapshot(self) -> tuple[list[Machine], ConnectionCapacity]:
        async with self._uow() as session:
            reports = await PresenceRepository(session).reports()
            capacity = await read_capacity(session)
        machines = [
            Machine(
                name=name,
                last_seen=at,
                online=age < STALE_AFTER,
                **Capability.model_validate_json(data).model_dump(),
            )
            for name, at, age, data in reports
        ]
        mark_drift(machines)
        mark_capacity(machines, capacity)
        return machines, capacity

    async def check_ready(self, repository: str) -> bool:
        """Allow setup recovery but refuse mismatched check inputs."""
        machines, _ = await self._snapshot()
        machine = next((m for m in machines if m.name == self._settings.factory_id), None)
        if machine is None or not machine.online or not machine.compatible:
            return False
        repo = next((r for r in machine.repositories if r.name == repository), None)
        if repo is None or repo.blockers:
            return False
        tracked = await self._services.get(RepositoryService).list()
        local = next((r for r in tracked if r.name == repository), None)
        if local is None:
            return False
        current = await self._checkout(repository, Path(local.path))
        return (
            not current.blockers
            and current.revision == repo.revision
            and current.lockfile == repo.lockfile
            and current.commit == repo.commit
        )

    async def local_preflight(self, repository: str) -> str:
        """Check local launch prerequisites without requiring a shared heartbeat."""
        checks = self._services.get(CheckService)
        if repository in await checks.machine_incidents():
            return "Check environment failed. Fix setup and verify again in Repositories."
        tip, tools, _ = await checks.readiness(repository)
        if tip is None:
            return "Default branch unavailable. Check the local checkout in Repositories."
        if tools.missing:
            return "Missing tools on the Factory host: " + ", ".join(tools.missing)
        return ""

    async def blockers(self) -> dict[str, str]:
        """The local automatic dispatcher uses the same reasons shown to the owner."""
        machines, _ = await self._snapshot()
        for machine in machines:
            if machine.name == self._settings.factory_id and machine.online:
                if not machine.agents and not machine.runtimes:
                    return {
                        r.name: "No available agents on this machine" for r in machine.repositories
                    }
                return {
                    r.name: "; ".join(r.blockers)
                    or (
                        "Check environment failed. Rerun the setup check."
                        if r.environment_failed
                        else ""
                    )
                    for r in machine.repositories
                }
        return {}

    async def dashboard(self) -> Swarm:
        """Combine current queue decisions and running work with the last host probes."""
        machines, capacity = await self._snapshot()
        active = await self._services.get(RunService).active_runs()
        async with self._uow() as session:
            for machine in machines:
                for item in active:
                    run = item.run
                    if run.factory_id == machine.name:
                        machine.running.append(
                            f"{run.repository}/{run.ticket_key} · {run.stage} · {run.agent}"
                        )
                        machine.cost += run.cost or 0
                plan = await QueueRepository(session, machine.name).decisions()
                machine.waiting = [
                    f"{ticket} · {p.reason}" for ticket, p in plan.items() if p.reason
                ]
        return Swarm(
            local=self._settings.factory_id,
            machines=machines,
            connection_limit=capacity.maximum,
            headroom=capacity.headroom,
            reserved=capacity.reserved,
            clients=capacity.clients,
            unknown=capacity.unknown,
        )

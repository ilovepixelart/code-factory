"""Read a bounded number of tracked checkouts against one installation snapshot."""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from code_factory.checks.service import CheckService
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.services import Services
from code_factory.settings.models import ships
from code_factory.settings.service import SettingsService

if TYPE_CHECKING:
    from code_factory.checks.models import MainRecord
    from code_factory.settings.models.config import RepositoryConfig

PROBES = 3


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


def _configure(row: Checkout, config: RepositoryConfig) -> None:
    agents = config.agents
    row.publishes = ships(agents)
    checks = config.checks
    if checks is not None:
        if checks.fast is not None:
            row.gates.append("Quick")
        if any(
            (
                checks.command,
                checks.format_check,
                checks.lint,
                checks.typecheck,
                checks.coverage,
            )
        ):
            row.gates.append("Ticket")
        if checks.main is not None:
            row.gates.append("Main")
    if agents is not None:
        row.slots = agents.slots or 1
        row.sandbox = agents.sandbox is not False
        row.budget = agents.monthly_budget_usd
    row.revision = hashlib.sha256(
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


class CheckoutProbes:
    """Bound Git and filesystem work across simultaneous scans, including dispatch checks."""

    def __init__(self, services: Services) -> None:
        self._services = services
        self._slots = asyncio.Semaphore(PROBES)
        # Keep at most one settings query in the pool while other checkouts do host I/O.
        self._reading = asyncio.Lock()

    async def scan(self, roots: dict[str, Path]) -> list[Checkout]:
        """Preserve repository order even when a slower probe finishes last."""
        names = iter(roots)
        results: dict[str, Checkout] = {}

        async def worker() -> None:
            for name in names:
                results[name] = await self.one(name, roots)

        async with asyncio.TaskGroup() as group:
            for _ in range(min(len(roots), PROBES)):
                group.create_task(worker())
        return [results[name] for name in roots]

    async def one(self, name: str, roots: dict[str, Path]) -> Checkout:
        """Refresh one tracked checkout using all roots as untrusted program locations."""
        async with self._slots:
            return await self._checkout(name, roots)

    async def _checkout(self, name: str, roots: dict[str, Path]) -> Checkout:
        checkout = Checkout(name=name)
        root = roots[name]
        try:
            async with self._reading:
                config = await self._services.get(SettingsService).load(root)
            _configure(checkout, config)
            checkout.lockfile = await asyncio.to_thread(_lockfile, root)
            tip, tools, checkout.check_revision = await self._services.get(CheckService).readiness(
                name, config, roots
            )
            checkout.commit = tip or ""
            if not checkout.commit:
                checkout.blockers.append("Default branch is unavailable")
            checkout.tools = list(tools.found)
            checkout.blockers.extend(f"Missing {tool}" for tool in tools.missing)
        except CodeFactoryError, OSError:
            checkout.blockers.append("Checkout or settings unavailable")
        return checkout

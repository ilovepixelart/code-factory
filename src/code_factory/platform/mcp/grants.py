"""Local MCP decisions and aggregate usage. Store no arguments, outputs or tokens."""

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Literal

from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field, model_validator

from code_factory.platform.errors import ForbiddenError


class GrantRule(BaseModel):
    """An owner decision bound to a particular tool definition."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=256)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    mode: Literal["ask", "allow", "block"] = "ask"
    repository: str = Field(default="", max_length=255)
    agent: str = Field(default="", max_length=255)

    @model_validator(mode="after")
    def scope(self) -> GrantRule:
        """Automatic delegation always requires an exact pair."""
        if (self.repository or self.agent) and not (
            self.mode == "allow" and self.repository and self.agent
        ):
            raise ValueError("Select Allow and provide both repository and agent.")
        return self

    def permits(self, repository: str, agent: str) -> bool:
        """An empty pair is owner only."""
        return bool(
            repository
            and agent
            and self.mode == "allow"
            and (repository, agent) == (self.repository, self.agent)
        )


class Usage(BaseModel):
    """Per-server totals. Text length is an estimate of potential prompt size."""

    calls: int = 0
    failures: int = 0
    elapsed_ms: int = 0
    characters: int = 0


class Decisions(BaseModel):
    """Rules and measurements for one endpoint."""

    rules: dict[str, GrantRule] = Field(default_factory=dict)
    usage: Usage = Field(default_factory=Usage)


def fingerprint(name: str, description: str, schema: object) -> str:
    """Changing tool text or input schema invalidates any automatic grant."""
    raw = json.dumps([name, description, schema], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


class Grants:
    """Each file is replaced atomically, serialized across local processes."""

    def __init__(self, root: Path, server_id: str) -> None:
        self.path = root / "controls" / (server_id + ".json")

    def read(self) -> Decisions:
        """Default to owner confirmation without any automatic access."""
        try:
            return Decisions.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return Decisions()

    def check(
        self, name: str, digest: str, scope: tuple[str, str] | None, *, automatic: bool = False
    ) -> None:
        """A grant to a run is never implied by the owner's ability to use a tool."""
        rule = self.read().rules.get(name)
        if rule and (rule.mode == "block" or rule.fingerprint != digest):
            raise ForbiddenError("Tool blocked or changed. Review its permissions in Agents → MCP.")
        if automatic and (not rule or rule.mode != "allow"):
            raise ForbiddenError("Tool permission changed. Review this call again.")
        if scope is not None and (not rule or not rule.permits(*scope)):
            raise ForbiddenError("This repository and agent have no grant for this tool.")

    def update(
        self, *, rule: GrantRule | None = None, usage: Usage | None = None, clear: bool = False
    ) -> None:
        """Accumulate only counters and owner decisions."""
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with FileLock(str(self.path) + ".lock", timeout=4):
            if clear:
                self.path.unlink(missing_ok=True)
                return
            current = self.read()
            if rule:
                current.rules[rule.name] = rule
            if usage:
                current.usage.calls += usage.calls
                current.usage.failures += usage.failures
                current.usage.elapsed_ms += usage.elapsed_ms
                current.usage.characters += usage.characters
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as out:
                out.write(current.model_dump_json().encode())
            Path(out.name).replace(self.path)

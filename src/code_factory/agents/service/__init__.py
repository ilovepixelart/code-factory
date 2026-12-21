"""The agents service: the one public API of the module.

Other modules import this package and `code_factory.agents.models`, nothing else.
"""

from pathlib import Path

from pydantic import SecretStr

from code_factory.agents.adapters.credentials import CredentialStore
from code_factory.agents.models.answers import AgentFacts, UndoStep
from code_factory.agents.models.claude_agents import ClaudeAgentList
from code_factory.agents.service.broker import BrokerSource
from code_factory.agents.service.checks import ChecksService
from code_factory.agents.service.connections import ConnectionsService
from code_factory.agents.service.kit import CommandParts, KitService, StartKit
from code_factory.agents.service.roster import RosterService
from code_factory.platform.errors import UnavailableError

__all__ = ["AgentService", "CommandParts", "StartKit"]


class AgentService(RosterService, ConnectionsService, ChecksService, KitService, BrokerSource):
    """Agents, connections, model checks, keys, Claude Code's agent files and the broker's reads."""

    async def dispatch_agents(self, state_dir: Path) -> list[AgentFacts]:
        """Apply machine-local readiness to each candidate before the team chooses one."""
        agents = await self.team_agents()
        if not agents:
            return []
        installed = await self.local_harnesses(state_dir)
        ready = await self.ready_connections() if any(a.connection for a in agents) else set()
        result: list[AgentFacts] = []
        for agent in agents:
            reason = agent.refusal
            if not reason and agent.connection and agent.connection not in ready:
                reason = "Check local credentials for this agent"
            if not reason and not installed.get(agent.runtime, False):
                reason = f"Missing {agent.runtime} on this machine"
            result.append(agent.model_copy(update={"refusal": reason}))
        return result

    async def undo(self, step: UndoStep) -> None:
        """Apply the inverse of a write; `ConflictError` when its target changed since."""
        if step.kind.startswith("connection."):
            await self.undo_connection(step)
        else:
            await self.undo_agent(step)

    async def read_key(self, name: str) -> SecretStr | None:
        """The key `name` from the credential store, else the environment; never logged."""
        return await self._store.read(name)

    async def key_set(self, name: str) -> bool:
        """Whether the key is set; never its value."""
        return await self._store.has(name)

    async def store_key(self, name: str) -> int:
        """Store a key by name: the store prompts on the terminal; the exit code."""
        return await self._store.store(name)

    async def save_provider_token(self, name: str, secret: SecretStr) -> None:
        """Write only a new service-generated Git provider key."""
        if not name.startswith("CF_GIT_PROVIDER_") or not isinstance(self._store, CredentialStore):
            raise UnavailableError("Secure provider storage is unavailable.")
        await self._store.store_pasted(name, secret)

    async def forget_key(self, name: str) -> bool:
        """Remove the key from the credential store."""
        return await self._store.remove(name)

    async def claude_agents(self, project_roots: list[Path]) -> ClaudeAgentList:
        """Claude Code's own agent files, read only."""
        return await self._files.find(project_roots)

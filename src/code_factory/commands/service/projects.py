"""Owner-facing Git connections and managed repository onboarding."""

import asyncio
import logging
import re
import shutil
from collections import defaultdict
from functools import partial
from pathlib import Path
from uuid import uuid4

import anyio
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from code_factory.agents.service import AgentService
from code_factory.commands.service.catalog import catalog, namespace_for
from code_factory.commands.service.managed import clone
from code_factory.git.service import GitService
from code_factory.platform.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnavailableError,
)
from code_factory.platform.text.git_auth import ManagedRemote
from code_factory.platform.text.git_host import GitHost, hosted_repository
from code_factory.repositories.service import RepositoryService
from code_factory.settings.service import Projects, Provider, SettingsService

logger = logging.getLogger(__name__)


class RequestBody(BaseModel):
    """Reject unknown project fields."""

    model_config = ConfigDict(extra="forbid")


class ProviderInput(RequestBody):
    """Namespace with optional write-only token."""

    host: GitHost
    namespace: str = Field(max_length=255)
    token: SecretStr | None = None
    replace_id: str | None = None


class Connection(BaseModel):
    """Public provider details."""

    id: str
    host: GitHost
    namespace: str
    token_set: bool


class Selection(RequestBody):
    """A catalog entry to revalidate before cloning."""

    provider: str
    origin: str


class Update(RequestBody):
    """A revision-checked project edit."""

    revision: int = Field(ge=0)
    config: str
    allow_override: bool = False


class Editor(Update):
    """Current configuration and repository identity."""

    override_keys: list[str]
    problem: str
    origin: str | None
    provider: str | None


def connection(provider: Provider) -> Connection:
    """Hide credential names and values."""
    return Connection(
        id=provider.id,
        host=provider.host,
        namespace=provider.namespace,
        token_set=bool(provider.credential),
    )


def _validated_token(body: ProviderInput) -> SecretStr | None:
    token = body.token
    if token is not None and not re.fullmatch(r"[!-~]{1,4096}", token.get_secret_value()):
        raise BadRequestError("Enter a valid personal access token.")
    if token is None and body.host == GitHost.AZURE:
        raise BadRequestError("Azure DevOps requires a personal access token.")
    return token


class ProjectService:
    """Onboard repositories under the local state directory."""

    def __init__(
        self,
        repositories: RepositoryService,
        settings: SettingsService,
        agents: AgentService,
        state: Path,
        git: GitService,
    ) -> None:
        self.repositories = repositories
        self.settings = settings
        self.agents = agents
        self.state = state
        self.git = git
        self.locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    @property
    def store(self) -> Projects:
        """The profile-local project registry."""
        if self.settings.projects is None:
            raise UnavailableError("Repository settings storage is unavailable.")
        return self.settings.projects

    async def configure(self, body: ProviderInput) -> Connection:
        """Verify access before storing the credential."""
        namespace = namespace_for(body.host, body.namespace)
        token = _validated_token(body)
        previous = (
            await self.store.provider(body.replace_id) if body.replace_id is not None else None
        )
        if previous and (
            previous.host != body.host or previous.namespace != namespace or token is None
        ):
            raise BadRequestError("Use a new token for the same provider and account.")
        identity = previous.id if previous else uuid4().hex
        account = (
            f"CF_GIT_PROVIDER_{identity.upper()}_{uuid4().hex.upper()}" if token is not None else ""
        )
        item = Provider(identity, body.host, namespace, account)
        await catalog(item, token)
        if token is not None:
            await self.agents.save_provider_token(account, token)
        try:
            await self.store.connect(item, previous)
        except Exception:
            if account:
                await self._discard_key(account)
            raise
        if previous and previous.credential:
            await self._discard_key(self._account(previous))
        return connection(item)

    async def _discard_key(self, account: str) -> None:
        if not await self.agents.forget_key(account):
            logger.warning(
                "Could not confirm Git provider token removal. Check the local credential "
                "store and revoke any unused token with the provider."
            )

    @staticmethod
    def _account(provider: Provider) -> str:
        if not re.fullmatch(
            r"CF_GIT_PROVIDER_" + re.escape(provider.id.upper()) + r"_[0-9A-F]{32}",
            provider.credential,
        ):
            raise ConflictError("Invalid provider credential reference.")
        return provider.credential

    async def key(self, provider: Provider) -> SecretStr | None:
        """Resolve only the key assigned to this provider."""
        if not provider.credential:
            return None
        key = await self.agents.read_key(self._account(provider))
        if key is None:
            raise ConflictError("Provider credential unavailable on this Factory.")
        return key

    async def managed_origin(self, root: Path) -> ManagedRemote | None:
        """Resolve auth only for the exact managed main checkout, never a ticket tree."""
        project = await self.store.read(root)
        if project.origin is None or project.provider is None:
            return None
        if not await anyio.to_thread.run_sync(self._owned, root):
            raise ConflictError("Managed checkout is missing or its path changed.")
        provider = await self.store.provider(project.provider)
        remote = hosted_repository(project.origin)
        if (
            not remote
            or remote.web != project.origin
            or remote.host != provider.host
            or not "/".join(remote.parts).casefold().startswith(provider.namespace.casefold() + "/")
        ):
            raise ConflictError("Managed repository identity changed.")
        return ManagedRemote(remote, await self.key(provider))

    def _owned(self, root: Path) -> bool:
        return (
            root.parent.parent == self.state / "projects"
            and root.parent.name.startswith("checkout-")
            and root.resolve() == root
            and (root / ".git").is_dir()
            and not (root / ".git").is_symlink()
        )

    async def options(self, identity: str) -> list[str]:
        """List the available canonical repository links."""
        item = await self.store.provider(identity)
        return [r.web for r in await catalog(item, await self.key(item))]

    async def create(self, body: Selection) -> str:
        """Register a managed clone and its settings atomically."""
        provider = await self.store.provider(body.provider)
        key = await self.key(provider)
        options = await catalog(provider, key)
        remote = next((r for r in options if r.web == body.origin), None)
        if not remote:
            raise BadRequestError("Select a repository from this provider.")
        name = remote.parts[-1]
        async with self.locks[name]:
            try:
                existing = await self.repositories.get(name)
            except NotFoundError:
                existing = None
            if existing:
                project = await self.store.read(existing)
                if project.origin != remote.web or project.provider != provider.id:
                    raise ConflictError("A different repository already uses this repository name.")
                if not await anyio.to_thread.run_sync(self._owned, existing):
                    raise ConflictError("Managed checkout is missing. Restore it before retrying.")
                if not await self.git.matches_origin(name, remote.web):
                    raise ConflictError("Managed Git origin changed. Restore the selected remote.")
                return name
            root = await clone(self.state, remote, key)
            try:
                await self.repositories.track(
                    root,
                    initialize=partial(
                        self.store.initialize, root=root, provider=provider.id, origin=remote.web
                    ),
                )
            except ConflictError:
                await anyio.to_thread.run_sync(shutil.rmtree, root.parent)
                raise
            return name

    async def edit(self, name: str) -> Editor:
        """Preview the effective configuration."""
        root = await self.repositories.get(name)
        project = await self.settings.editable(root)
        keys: list[str] = []
        problem = ""
        try:
            _, keys = await self.settings.effective(root, project)
        except UnavailableError as exc:
            problem = str(exc)
        return Editor(
            config=project.config or "",
            revision=project.revision,
            allow_override=project.allow_override,
            override_keys=keys,
            problem=problem,
            origin=project.origin,
            provider=project.provider,
        )

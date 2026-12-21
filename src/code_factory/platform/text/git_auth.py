"""HTTP authentication for the recognized public Git providers."""

import base64
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import SecretStr

from code_factory.platform.text.git_host import GitHost, HostedRepository


def provider_headers(host: GitHost, token: str, *, git: bool = False) -> dict[str, str]:
    """Construct credentials for Git or the provider API."""
    if not token:
        return {}
    if not git and host == GitHost.GITLAB:
        return {"PRIVATE-TOKEN": token}
    if not git and host == GitHost.GITHUB:
        return {"Authorization": "Bearer " + token}
    user = {GitHost.GITHUB: "x-access-token", GitHost.GITLAB: "oauth2", GitHost.AZURE: ""}[host]
    value = base64.b64encode(f"{user}:{token}".encode()).decode("ascii")
    return {"Authorization": "Basic " + value}


@dataclass(frozen=True)
class ManagedRemote:
    """Authentication for one canonical repository, never a host-wide Git setting."""

    remote: HostedRepository
    key: SecretStr | None

    def environment(self) -> dict[str, str]:
        """Supply a path-scoped header only to a trusted Git transport process."""
        if self.key is None:
            return {}
        header = provider_headers(self.remote.host, self.key.get_secret_value(), git=True)[
            "Authorization"
        ]
        return {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{self.remote.web}.extraHeader",
            "GIT_CONFIG_VALUE_0": "Authorization: " + header,
        }


OriginLookup = Callable[[Path], Awaitable[ManagedRemote | None]]

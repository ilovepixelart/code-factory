"""Canonical public-cloud repository identities from HTTPS and SSH Git remotes."""

import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote, unquote, urlsplit

MIN_NAMESPACE_PARTS = 2
AZURE_REPO_PARTS = 3
AZURE_WEB_PARTS = 4


class GitHost(StrEnum):
    """Supported hosted Git services."""

    GITHUB = "github"
    GITLAB = "gitlab"
    AZURE = "azure"


@dataclass(frozen=True, slots=True)
class HostedRepository:
    """A repository path relative to its provider's public cloud instance."""

    host: GitHost
    parts: tuple[str, ...]

    @property
    def web(self) -> str:
        """The canonical browser URL without credentials."""
        parts = [quote(part, safe="") for part in self.parts]
        if self.host == GitHost.AZURE:
            org, project, repo = parts
            return f"https://dev.azure.com/{org}/{project}/_git/{repo}"
        domain = "github.com" if self.host == GitHost.GITHUB else "gitlab.com"
        return f"https://{domain}/{'/'.join(parts)}"

    def file_url(self, path: str) -> str:
        """Open a repository-relative file on the provider's default branch."""
        encoded = quote(path, safe="/-_.!~*'()")
        if self.host == GitHost.AZURE:
            return f"{self.web}?path=/{encoded}"
        route = "-/blob" if self.host == GitHost.GITLAB else "blob"
        return f"{self.web}/{route}/HEAD/{encoded}"

    def review_url(self, number: int) -> str:
        """Link to a repository-scoped review request."""
        route = {
            GitHost.GITHUB: "pull",
            GitHost.GITLAB: "-/merge_requests",
            GitHost.AZURE: "pullrequest",
        }
        return f"{self.web}/{route[self.host]}/{number}"

    def review_number(self, url: str) -> int | None:
        """Decode a canonical review URL belonging to this exact repository."""
        raw = url.rsplit("/", 1)[-1]
        if not re.fullmatch(r"[1-9]\d{0,11}", raw, re.ASCII):
            return None
        number = int(raw)
        return number if self.review_url(number) == url else None


def _azure_parts(domain: str, parts: list[str]) -> list[str]:
    if domain == "ssh.dev.azure.com" and parts[:1] == ["v3"]:
        return parts[1:]
    if domain == "dev.azure.com" and len(parts) == AZURE_WEB_PARTS and parts[2] == "_git":
        return [*parts[:2], parts[3]]
    legacy = re.fullmatch(r"([a-z0-9-]+)\.visualstudio\.com", domain)
    if legacy:
        if parts[:1] == ["DefaultCollection"]:
            parts = parts[1:]
        if len(parts) == AZURE_REPO_PARTS and parts[1] == "_git":
            return [legacy[1], parts[0], parts[2]]
    return []


def _ssh_url(remote: str) -> str:
    """Older Azure remotes may use the organization as the SSH user."""
    legacy = re.fullmatch(r"([\w-]+)@vs-ssh\.visualstudio\.com:v3/([^/]+)/(.+)", remote, re.ASCII)
    if legacy and legacy[1] in {"git", legacy[2]}:
        return f"ssh://git@ssh.dev.azure.com/v3/{legacy[2]}/{legacy[3]}"
    scp = re.fullmatch(r"git@([\w.-]+):(.+)", remote)
    return f"ssh://git@{scp[1]}/{scp[2]}" if scp else remote


def hosted_repository(remote: str) -> HostedRepository | None:
    """Recognize public cloud remotes and reject traversal or embedded path separators."""
    try:
        url = urlsplit(_ssh_url(remote.strip()))
        domain = url.hostname or ""
        if url.port is not None or url.query or url.fragment or url.scheme not in {"ssh", "https"}:
            return None
    except ValueError:
        return None
    parts = [unquote(p) for p in url.path.strip("/").removesuffix(".git").split("/")]
    if any(not p or p in {".", ".."} or re.search(r"[/\\\x00-\x1f\x7f]", p) for p in parts):
        return None
    if domain == "gitlab.com" and len(parts) >= MIN_NAMESPACE_PARTS:
        return HostedRepository(GitHost.GITLAB, tuple(parts))
    if domain == "github.com" and len(parts) == MIN_NAMESPACE_PARTS:
        return HostedRepository(GitHost.GITHUB, tuple(parts))
    azure = _azure_parts(domain, parts)
    return HostedRepository(GitHost.AZURE, tuple(azure)) if len(azure) == AZURE_REPO_PARTS else None

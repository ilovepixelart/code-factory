"""Read a local plugin repository at one immutable revision."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import anyio

from code_factory.git.adapters.folders import exists
from code_factory.git.adapters.runner import GitRunner
from code_factory.platform.errors import BadRequestError, UnavailableError

_SKILL = re.compile(r"(?:[\w.-]+/)*skills/[\w.-]+/SKILL\.md")


class PluginTree:
    """Only committed regular blobs can supply instructions or invocation policy."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.source = str(root)
        self.runner = GitRunner((root,))

    @classmethod
    def marketplace(cls, state: Path, source: str) -> PluginTree:
        """Map credential-free public GitHub URLs to workspace-local object stores."""
        if source.startswith("/"):
            return cls(Path(source))
        if not re.fullmatch(
            r"https://github[.]com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}",
            source,
        ):
            raise BadRequestError(
                "Use an absolute checkout path or https://github.com/owner/repository"
            )
        key = hashlib.sha256(source.encode()).hexdigest()
        tree = cls(state / "marketplace-cache" / key)
        tree.source = source
        return tree

    async def refresh(self) -> None:
        """Fetch only the default branch, without credentials, hooks or a working tree."""
        if not self.source.startswith("https://"):
            return
        await anyio.Path(self.root).mkdir(mode=0o700, parents=True, exist_ok=True)
        env = {
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "0",
            "GIT_ALLOW_PROTOCOL": "https",
            "GIT_ASKPASS": "",
            "GIT_TERMINAL_PROMPT": "0",
        }
        if not await exists(self.root / ".git"):
            await self.runner.checked(self.root, ["init", "--template=", "-b", "catalog"], env=env)
        result = await self.runner.run(
            self.root,
            [
                "-c",
                "http.followRedirects=false",
                "-c",
                "credential.helper=",
                "-c",
                "core.hooksPath=/dev/null",
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "--update-head-ok",
                "--depth=1",
                self.source,
                "+HEAD:refs/heads/catalog",
            ],
            env=env,
        )
        if not result.ok:
            raise BadRequestError(
                "Cannot fetch repository. Use a local checkout for private repositories."
            )

    async def catalog(self, ref: str) -> tuple[str, dict[str, str]]:
        """Resolve the ref once and retain nonregular entries as blocked paths."""
        if not self.root.is_absolute() or not await exists(self.root / ".git"):
            raise BadRequestError("Choose the root of a local Git checkout")
        commit = await self.runner.checked(
            self.root, ["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"]
        )
        result = await self.runner.run(self.root, ["ls-tree", "-rz", commit])
        if not result.ok or result.truncated:
            raise UnavailableError("Cannot read the complete plugin tree")
        blobs = {}
        for entry in result.stdout.split("\0"):
            info, _, path = entry.partition("\t")
            if info.startswith(("100644 blob ", "100755 blob ")):
                blobs[path] = info.split()[-1]
            elif path:
                blobs[path] = ""
        return commit, blobs

    @staticmethod
    def paths(blobs: dict[str, str]) -> list[str]:
        """List portable skill paths across all plugins."""
        return sorted(path for path, oid in blobs.items() if oid and _SKILL.fullmatch(path))

    async def text(self, oid: str, limit: int) -> str:
        """Reject incomplete, binary or oversized instructions."""
        if oid:
            result = await self.runner.run(self.root, ["cat-file", "blob", oid], cap=limit)
            if (
                result.ok
                and not result.truncated
                and not {"\0", "\ufffd"}.intersection(result.stdout)
            ):
                return result.stdout
        raise BadRequestError("Expected a regular, complete UTF-8 skill or policy within the limit")

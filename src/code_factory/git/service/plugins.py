"""Read a local plugin repository at one immutable revision."""

import re
from pathlib import Path

from code_factory.git.adapters.runner import GitRunner
from code_factory.platform.errors import BadRequestError, UnavailableError

_SKILL = re.compile(r"(?:[\w.-]+/)*skills/[\w.-]+/SKILL\.md")


class PluginTree:
    """Only committed regular blobs can supply instructions or invocation policy."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.runner = GitRunner((root,))

    async def catalog(self, ref: str) -> tuple[str, dict[str, str]]:
        """Resolve the ref once and retain nonregular entries as blocked paths."""
        if not self.root.is_absolute() or not (self.root / ".git").exists():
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

"""Opt-in Markdown imports shared by both agent runtimes."""

from pathlib import Path

import anyio

from code_factory.git.service import PluginTree
from code_factory.platform.errors import BadRequestError
from code_factory.repositories.service import RepositoryService
from code_factory.runs.adapters.plugins import PluginStore, Snapshot
from code_factory.runs.models import SkillOffer
from code_factory.runs.rules import guidance
from code_factory.runs.service.guidance import Guidance


def include_plugins(
    base: Guidance, installed: dict[str, Snapshot], commit: str, selected: list[str] | None = None
) -> Guidance:
    """Add owner-selected instructions and record only provenance in activity."""
    if not installed:
        return base
    sections = {
        f"{name}@{source.revision}:{path}": body
        for name, source in sorted(installed.items())
        for path, body in source.skills.items()
        if selected is None or f"{name}:{path}" in selected
    }
    if not sections:
        return base
    text = (
        "\n\nPlugin skills. Apply only to matching tasks. Factory permissions still apply. "
        "Only the instructions are supplied. Do not assume plugin tools or files are available."
    )
    for key, body in sections.items():
        text += f"\n\n{key}\n{body}"
    if len(text.encode()) > guidance.INLINE_BYTES:
        raise BadRequestError("Installed plugin skills exceed 48 KB. Select fewer skills")
    previous = base.skills or SkillOffer(revision=commit, candidates=0, offered=(), explicit=True)
    offer = SkillOffer(
        revision=previous.revision,
        candidates=previous.candidates + len(sections),
        offered=(*previous.offered, *sections),
        inline=(*previous.inline, *sections),
        explicit=previous.explicit,
    )
    return Guidance(base.text + text, offer)


async def load_plugins(
    store: PluginStore, name: str, tree: PluginTree, ref: str, paths: list[str]
) -> Snapshot:
    """Validate the whole selection before replacing an existing source."""
    commit, blobs = await tree.catalog(ref)
    available = tree.paths(blobs)
    skills = {}
    for path in dict.fromkeys(paths):
        if path not in available:
            raise BadRequestError(f"Unknown plugin skill: {path}")
        body = await instructions(tree, blobs, path)
        skills[path] = body
    snapshot = Snapshot(source=str(tree.root), revision=commit, skills=skills)
    include_plugins(Guidance(), {**await store.installed(), name: snapshot}, commit)
    await anyio.to_thread.run_sync(store.save, name, snapshot)
    return snapshot


def plugin_store(state: Path, project: Path) -> PluginStore:
    """Select the owner's project checkout."""
    if not (project / ".git").exists():
        raise BadRequestError("Choose a project checkout root with --project")
    return PluginStore(state, project)


async def instructions(tree: PluginTree, blobs: dict[str, str], path: str) -> str:
    """Use the same invocation checks for preview and import."""
    body = await tree.text(blobs[path], guidance.INLINE_BYTES)
    policy_path = path.removesuffix("SKILL.md") + "agents/openai.yaml"
    policy = (
        await tree.text(blobs[policy_path], guidance.HEADER_CHARS) if policy_path in blobs else None
    )
    if not body.strip() or guidance.description(body, policy) is None:
        raise BadRequestError(f"Empty, invalid or manual-only skill: {path}")
    return body


class PluginService:
    """Board access to local sources and the CLI's project snapshots."""

    def __init__(self, state: Path, repositories: RepositoryService) -> None:
        self.state = state
        self.repositories = repositories

    async def store(self, project: str) -> PluginStore:
        """Resolve a tracked project on this board."""
        return PluginStore(self.state, await self.repositories.get(project))

    async def sources(self, project: str) -> dict[str, dict[str, object]]:
        """List installed paths without transmitting private instructions."""
        loaded = await (await self.store(project)).installed()
        return {
            name: {"source": snap.source, "revision": snap.revision, "paths": list(snap.skills)}
            for name, snap in loaded.items()
        }

    async def remove(self, project: str, name: str) -> None:
        """Forget one source."""
        store = await self.store(project)
        await anyio.to_thread.run_sync(store.save, name, None)

    async def selection(self, project: str, ticket: str) -> dict[str, list[str] | None]:
        """Return project choices and the saved subset."""
        store = await self.store(project)
        loaded = await store.installed()
        return {
            "available": [
                f"{name}:{path}" for name, snap in loaded.items() for path in snap.skills
            ],
            "selected": await anyio.to_thread.run_sync(store.selection, ticket),
        }

    async def choose(self, project: str, ticket: str, paths: list[str] | None) -> None:
        """Only allow installed skills on a ticket."""
        store = await self.store(project)
        if paths is not None and not set(paths).issubset(
            (await self.selection(project, ticket))["available"] or []
        ):
            raise BadRequestError("Skill list changed. Reopen the picker.")
        await anyio.to_thread.run_sync(store.choose, ticket, paths)

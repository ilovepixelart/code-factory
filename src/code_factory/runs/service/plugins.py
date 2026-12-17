"""Opt-in Markdown imports shared by both agent runtimes."""

from pathlib import Path

import anyio

from code_factory.git.service import PluginTree
from code_factory.platform.errors import BadRequestError
from code_factory.repositories.service import RepositoryService
from code_factory.runs.adapters.plugins import PluginStore, Snapshot, SnapshotStore
from code_factory.runs.models import SkillOffer
from code_factory.runs.rules import guidance
from code_factory.runs.service.guidance import Guidance


def include_plugins(
    base: Guidance,
    installed: dict[str, Snapshot],
    commit: str,
    selected: list[str] | None = None,
    *,
    stage: str = "",
) -> Guidance:
    """Add owner-selected instructions and record only provenance in activity."""
    if not installed:
        return base
    sections = {
        f"{name}@{source.revision}:{path}": body
        for name, source in sorted(installed.items())
        for path, body in source.skills.items()
        if (selected is None or f"{name}:{path}" in selected)
        and (not stage or path not in source.stages or stage in source.stages[path])
    }
    if not sections:
        return base
    text = (
        "\n\nPlugin skills. Apply only to matching tasks. Factory permissions still apply. "
        "Only the instructions are supplied. Do not assume plugin tools or files are available."
    )
    # Keep the existing selection limit on the original text, even for duplicate bodies.
    size = len(text.encode())
    seen: dict[str, str] = {}
    for key, body in sections.items():
        header = f"\n\n{key}\n"
        size += len(header.encode()) + len(body.encode())
        if body in seen:
            reference = f"Same instructions as {seen[body]}"
            if len(reference.encode()) < len(body.encode()):
                text += header + reference
                continue
        seen.setdefault(body, key)
        text += header + body
    if size > guidance.INLINE_BYTES:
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


async def load_plugins(  # noqa: PLR0913  # snapshot identity, selected files and stage filters
    store: PluginStore,
    name: str,
    tree: PluginTree,
    ref: str,
    paths: list[str],
    *,
    stages: dict[str, list[str]] | None = None,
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
    if stages is not None and (not stages.keys() <= skills.keys() or not all(stages.values())):
        raise BadRequestError("Stage choices require a selected skill and at least one stage")
    snapshot = Snapshot(source=tree.source, revision=commit, skills=skills, stages=stages or {})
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


async def skill_details(
    tree: PluginTree, ref: str, paths: list[str]
) -> dict[str, dict[str, object]]:
    """Describe committed skills without sending their contents back to the browser."""
    _, blobs = await tree.catalog(ref)
    allowed = set(tree.paths(blobs))
    if not set(paths) <= allowed:
        raise BadRequestError("Unknown skill")
    details: dict[str, dict[str, object]] = {}
    for path in dict.fromkeys(paths):
        try:
            text = await instructions(tree, blobs, path)
        except BadRequestError:
            details[path] = {"blocked": True, "description": "Unavailable for automatic runs"}
            continue
        tools = any(
            key in text for key in ("CLAUDE_PLUGIN_ROOT", "mcp__", "allowed-tools:", "$ARGUMENTS")
        )
        details[path] = {
            "description": guidance.description(text, None) or "",
            "dependencies": tools,
        }
    return details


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
            name: {
                "source": snap.source,
                "revision": snap.revision,
                "paths": list(snap.skills),
                **({"stages": snap.stages} if snap.stages else {}),
            }
            for name, snap in loaded.items()
        }

    @property
    def registry(self) -> SnapshotStore:
        """Workspace bookmarks contain no instructions."""
        return SnapshotStore(self.state / "skill-marketplaces")

    async def marketplaces(self) -> list[dict[str, object]]:
        """Combine shared bookmarks with existing pins, keeping checkout conflicts distinct."""
        entries = {
            (name, snap.source): snap.revision
            for name, snap in (await self.registry.installed()).items()
        }
        usage: dict[tuple[str, str], dict[str, dict[str, object]]] = {}
        for repo in await self.repositories.list():
            for name, snap in (await (await self.store(repo.name)).installed()).items():
                key = (name, snap.source)
                entries.setdefault(key, snap.revision)
                usage.setdefault(key, {})[repo.name] = {
                    "revision": snap.revision,
                    "paths": list(snap.skills),
                    **({"stages": snap.stages} if snap.stages else {}),
                }
        return [
            {
                "name": name,
                "source": source,
                "revision": revision,
                "projects": usage.get((name, source), {}),
            }
            for (name, source), revision in sorted(entries.items())
        ]

    async def connect(self, name: str, tree: PluginTree, ref: str) -> None:
        """Register a reviewed local source independently of project selection."""
        await tree.refresh()
        revision, blobs = await tree.catalog(ref)
        if not tree.paths(blobs):
            raise BadRequestError("No committed skills/*/SKILL.md files found")
        source = tree.source
        for item in await self.marketplaces():
            if item["name"] == name or item["source"] == source:
                raise BadRequestError("This name or checkout is already in the workspace")
        await self._remember(name, source, revision)

    async def _remember(self, name: str, source: str, revision: str) -> None:
        bookmark = Snapshot(source=source, revision=revision, skills={})
        await anyio.to_thread.run_sync(self.registry.save, name, bookmark)

    async def forget(self, name: str) -> None:
        """Only disconnect unused bookmarks."""
        if any(item["name"] == name and item["projects"] for item in await self.marketplaces()):
            raise BadRequestError("Disable this marketplace in all projects first")
        await anyio.to_thread.run_sync(self.registry.save, name, None)

    async def remove(self, project: str, name: str) -> None:
        """Forget one source."""
        store = await self.store(project)
        snap = (await store.installed()).get(name)
        if snap and snap.source and name not in await self.registry.installed():
            await self._remember(name, snap.source, snap.revision)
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

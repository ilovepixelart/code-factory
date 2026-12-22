"""Import selected Claude hooks from a committed revision and contain their commands."""

import json
import shlex
import sys
from pathlib import Path
from typing import Any, Literal

from anyio import Path as AsyncPath
from pydantic import BaseModel, ConfigDict, Field

from code_factory.agents.service import AgentService
from code_factory.git.service import GitService
from code_factory.platform.errors import UnavailableError
from code_factory.platform.programs import find_path, find_program
from code_factory.platform.services import Services
from code_factory.runs.adapters import files, guard_output
from code_factory.runs.ports import LaunchPlan
from code_factory.runs.service.codex import run_folder

SETTINGS_BYTES = 64_000


class _BaseCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["command"]
    command: str = Field(min_length=1)
    timeout: int = Field(default=30, gt=0, le=120)


class _Command(_BaseCommand):
    background: bool = Field(default=False, alias="async")


class _Edits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matcher: Literal["Edit", "Write", "Edit|Write", "Write|Edit"]
    hooks: list[_Command]


def edit_groups(text: str) -> list[_Edits]:
    """Select Edit/Write groups. Preserve order and reject unsupported semantics."""
    try:
        events = json.loads(text)["hooks"]["PostToolUse"]
        selected = [
            _Edits.model_validate(group)
            for group in (events if isinstance(events, list) else [])
            if isinstance(group, dict)
            and group.get("matcher") in ("Edit", "Write", "Edit|Write", "Write|Edit")
        ]
    except (KeyError, ValueError, TypeError) as error:
        raise UnavailableError("Invalid Claude PostToolUse edit hook configuration") from error
    if not any(group.hooks for group in selected):
        raise UnavailableError("No Edit or Write command hooks in committed .claude/settings.json")
    return selected


class _Guard(_BaseCommand):
    background: Literal[False] = Field(default=False, alias="async")
    condition: Literal["Bash(git commit *)", "Bash(git commit:*)", "Bash(git commit)"] | None = (
        Field(default=None, alias="if")
    )


class _Shell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matcher: Literal["Bash"]
    hooks: list[_Guard]


def commit_groups(text: str) -> list[_Shell]:
    """Only synchronous Bash commands can block a proposed commit."""
    try:
        events = json.loads(text)["hooks"]["PreToolUse"]
        selected = [
            _Shell.model_validate(group)
            for group in (events if isinstance(events, list) else [])
            if isinstance(group, dict) and group.get("matcher") == "Bash"
        ]
    except (KeyError, ValueError, TypeError) as error:
        raise UnavailableError("Invalid Claude PreToolUse Bash guard configuration") from error
    if not any(group.hooks for group in selected):
        raise UnavailableError("No Bash command guards in committed .claude/settings.json")
    return selected


type ProjectHooks = dict[str, list[dict[str, Any]]]


async def project_hooks(  # noqa: PLR0913  # launch context and independent opt-ins
    services: Services,
    state: Path,
    root: Path,
    plan: LaunchPlan,
    revision: str,
    *,
    edits: bool,
    commits: bool,
) -> ProjectHooks:
    """Build immutable per-run wrappers around committed project commands."""
    git = services.get(GitService)
    repository = plan.ticket.repository
    text = await git.read_file_at(repository, revision, ".claude/settings.json")
    if text is None or len(text.encode()) > SETTINGS_BYTES:
        raise UnavailableError(
            "Project hooks need a committed .claude/settings.json within 64000 bytes"
        )
    groups: list[_Edits | _Shell] = []
    if edits:
        groups.extend(edit_groups(text))
    if commits:
        groups.extend(commit_groups(text))
    tree = await AsyncPath(plan.tree.path).resolve()
    places = (state, root, Path(tree))
    srt = await find_program("srt", places)
    if srt is None:
        raise UnavailableError("Project hooks require srt on a trusted PATH")
    path = await find_path(places)
    home = run_folder(state, plan.run_id)
    scratch = home / "edit-hook-tmp"
    await AsyncPath(scratch).mkdir(parents=True, exist_ok=True, mode=0o700)
    policy = home / "edit-sandbox.json"
    kit = services.get(AgentService).kit
    protected = await git.protected_paths(repository, plan.tree.name)
    await files.write_atomic(
        policy,
        kit.process_settings(
            state=kit.state_forms(str(state), str(await AsyncPath(state).resolve())),
            hosts=[],
            writes=[str(tree), str(scratch)],
            reads=[str(tree), str(scratch)],
            denied=[str(tree / name) for name in (".git", ".claude", ".code-factory")]
            + list(map(str, protected)),
            keys=[],
        ),
    )
    prefix = [
        "/usr/bin/env",
        "-i",
        f"PATH={path}",
        f"HOME={await AsyncPath.home()}",
        f"XDG_RUNTIME_DIR={scratch}",
        f"CLAUDE_PROJECT_DIR={tree}",
        f"CLAUDE_CODE_TMPDIR={scratch}",
        "CODE_FACTORY_OFFLINE=1",
        str(srt),
        "--settings",
        str(policy),
        "-c",
    ]
    return await _wrappers(home, Path(tree), prefix, groups)


async def _wrappers(
    home: Path, tree: Path, prefix: list[str], groups: list[_Edits | _Shell]
) -> ProjectHooks:
    entries: ProjectHooks = {}
    for i, group in enumerate(groups):
        hooks = []
        for j, hook in enumerate(group.hooks):
            script = home / f"edit-{i}-{j}.sh"
            # srt creates Unix bridge sockets before entering its Linux sandbox. Keep its
            # own OS temp path short; give the command its private scratch once inside.
            command = 'export TMPDIR="$CLAUDE_CODE_TMPDIR"; ' + hook.command
            run = shlex.join([*prefix, command])
            line = f"exec {run}"
            if isinstance(hook, _Guard):
                # Bash pipefail preserves a blocking exit even when the filter sees no JSON.
                reader = shlex.join([sys.executable, "-I", guard_output.__file__])
                line = f"set -o pipefail\n{run} | {reader} || exit 2"
            await files.write_atomic(script, f"cd {shlex.quote(str(tree))} || exit 2\n{line}\n")
            hooks.append(_entry(hook, script))
        event = "PreToolUse" if isinstance(group, _Shell) else "PostToolUse"
        entries.setdefault(event, []).append({"matcher": group.matcher, "hooks": hooks})
    return entries


def _entry(hook: _Guard | _Command, script: Path) -> dict[str, Any]:
    shell = "/bin/bash" if isinstance(hook, _Guard) else "/bin/sh"
    entry: dict[str, Any] = {
        "type": "command",
        "timeout": hook.timeout,
        "command": shlex.join([shell, str(script)]),
    }
    if isinstance(hook, _Guard):
        entry["if"] = hook.condition or "Bash(git commit *)"
    elif hook.background:
        entry["async"] = True
    return entry

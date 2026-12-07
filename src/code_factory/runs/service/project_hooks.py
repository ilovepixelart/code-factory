"""Import selected Claude edit hooks from a committed revision and contain their commands."""

import json
import shlex
from pathlib import Path
from typing import Any, Literal

from anyio import Path as AsyncPath
from pydantic import BaseModel, ConfigDict, Field

from code_factory.agents.service import AgentService
from code_factory.git.service import GitService
from code_factory.platform.errors import UnavailableError
from code_factory.platform.programs import find_path, find_program
from code_factory.platform.services import Services
from code_factory.runs.adapters import files
from code_factory.runs.ports import LaunchPlan
from code_factory.runs.service.codex import run_folder

SETTINGS_BYTES = 64_000


class _Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["command"]
    background: bool = Field(default=False, alias="async")
    command: str = Field(min_length=1)
    timeout: int = Field(default=30, gt=0, le=120)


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


async def project_edit_hooks(
    services: Services, state: Path, root: Path, plan: LaunchPlan, revision: str
) -> list[dict[str, Any]]:
    """Build immutable per-run wrappers around committed project commands."""
    git = services.get(GitService)
    repository = plan.ticket.repository
    text = await git.read_file_at(repository, revision, ".claude/settings.json")
    if text is None or len(text.encode()) > SETTINGS_BYTES:
        raise UnavailableError(
            "Project edit hooks need a committed .claude/settings.json within 64000 bytes"
        )
    groups = edit_groups(text)
    tree = await AsyncPath(plan.tree.path).resolve()
    places = (state, root, Path(tree))
    srt = await find_program("srt", places)
    if srt is None:
        raise UnavailableError("Project edit hooks require srt on a trusted PATH")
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
        f"HOME={Path.home()}",
        f"XDG_RUNTIME_DIR={scratch}",
        f"CLAUDE_PROJECT_DIR={tree}",
        f"CLAUDE_CODE_TMPDIR={scratch}",
        "CODE_FACTORY_OFFLINE=1",
        str(srt),
        "--settings",
        str(policy),
        "-c",
    ]
    entries = []
    for i, group in enumerate(groups):
        hooks = []
        for j, hook in enumerate(group.hooks):
            script = home / f"edit-{i}-{j}.sh"
            # srt creates Unix bridge sockets before entering its Linux sandbox. Keep its
            # own OS temp path short; give the command its private scratch once inside.
            command = 'export TMPDIR="$CLAUDE_CODE_TMPDIR"; ' + hook.command
            await files.write_atomic(
                script,
                f"cd {shlex.quote(str(tree))} || exit 2\nexec {shlex.join([*prefix, command])}\n",
            )
            hooks.append(
                {
                    "type": "command",
                    "timeout": hook.timeout,
                    **({"async": True} if hook.background else {}),
                    "command": shlex.join(["/bin/sh", str(script)]),
                }
            )
        entries.append({"matcher": group.matcher, "hooks": hooks})
    return entries

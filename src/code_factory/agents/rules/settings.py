"""Claude Code's `--settings` JSON for a run: its hooks, its sandbox and what it is denied."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from code_factory.agents.models.constants import SECRET_FILES, SECRET_VARIABLES
from code_factory.agents.rules.hooks import MCP_TOKEN_VARIABLE, SERVER

# A run that wrote its worktree's `.claude` folder would have Claude Code's hooks there read as
# its own on a later start.
# A Claude Code allow rule naming an MCP server covers every tool it serves.
OWN_TOOLS = f"mcp__{SERVER}"
WORKTREE_CLAUDE = ("Edit(./.claude/**)", "Write(./.claude/**)")
RUNTIME_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
# The credentials the board puts into a run's own environment: the MCP server's token and the
# header that carries the run's telemetry token (and its general form, which a repository's
# endpoint may set).
BOARD_VARIABLES = (
    MCP_TOKEN_VARIABLE,
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
)


def _worktree_in(root: Path, readable: Sequence[str]) -> Path | None:
    """Return a readable existing directory strictly below this resolved state root."""
    try:
        root_real = root.resolve(strict=True)
    except OSError, RuntimeError, ValueError:
        return None
    for candidate_text in readable:
        try:
            real = Path(candidate_text).resolve(strict=True)
            relative = real.relative_to(root_real)
            candidate = root.joinpath(*relative.parts)
            if relative.parts and real.is_dir() and candidate.resolve(strict=True) == real:
                return candidate
        except OSError, RuntimeError, ValueError:
            continue
    return None


def _deny_state_siblings(root: Path, worktree: Path) -> list[tuple[str, bool]] | None:
    """Deny each sibling on the path to a worktree, or fail closed if enumeration fails."""
    result: list[tuple[str, bool]] = []
    current = root
    try:
        for part in worktree.relative_to(root).parts:
            next_path = current / part
            result.extend((str(item), True) for item in current.iterdir() if item.name != part)
            current = next_path
    except OSError, RuntimeError, ValueError:
        return None
    return result


def _state_denies(state: Sequence[str], readable: Sequence[str]) -> list[tuple[str, bool]]:
    """Deny app state except an existing run worktree, if it is inside the state folder.

    A managed checkout can live below the state folder. Denying the whole parent also denies the
    worktree, so for that one run deny each sibling along the path instead. If any path cannot be
    resolved or enumerated safely, keep the original whole-folder denial.
    """
    result: list[tuple[str, bool]] = []
    for root_text in state:
        root = Path(root_text)
        worktree = _worktree_in(root, readable)
        siblings = _deny_state_siblings(root, worktree) if worktree else None
        result.extend(siblings if siblings is not None else [(str(root), True)])
    return list(dict.fromkeys(result))


def denied_files(
    state: Sequence[str], kept: Sequence[str], *, readable: Sequence[str] = ()
) -> list[str]:
    """The permission rules that deny the file tools every secret and app state.

    Each secret is denied for reading, state for reading and editing except a run's own worktree,
    and every path in `kept` for editing; an absolute path is written with a leading `/`.
    """
    rules = [rule for path in SECRET_FILES for rule in (f"Read({path})", f"Read({path}/**)")]
    rules += WORKTREE_CLAUDE
    for path, recursive in _state_denies(state, readable):
        # State paths use an exact parent denial plus recursive sibling denials when a run's own
        # checkout is nested inside them. The exact parent still blocks reading or editing it.
        rules.append(f"Read(/{path})")
        if recursive:
            rules.append(f"Read(/{path}/**)")
        rules.append(f"Edit(/{path})")
        if recursive:
            rules.append(f"Edit(/{path}/**)")
    for path in kept:
        rules += [f"Edit(/{path})", f"Edit(/{path}/**)"]
    return rules


def denied_variables(keys: Sequence[str]) -> list[dict[str, str]]:
    """The variables a run's commands are denied.

    The secrets, the board's own credentials, the runtime's keys and `keys`.
    """
    names = [*SECRET_VARIABLES, *RUNTIME_VARIABLES, *BOARD_VARIABLES, *keys]
    return [{"name": name, "mode": "deny"} for name in names]


def sandbox_settings(
    state: Sequence[str],
    kept: Sequence[str],
    locks: Sequence[str],
    keys: Sequence[str],
    readable: Sequence[str] = (),
) -> dict[str, Any]:
    """The sandbox block: commands reach no host, no secret, and write only what is allowed."""
    protected = [path for path, recursive in _state_denies(state, readable) if recursive]
    filesystem: dict[str, Any] = {
        "denyRead": protected,
        "allowWrite": [*locks, *readable] if readable else list(locks),
        "denyWrite": [*protected, *kept],
    }
    if readable:
        filesystem["allowRead"] = list(readable)
    return {
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "network": {"allowedDomains": [], "strictAllowlist": True, "allowLocalBinding": False},
            "filesystem": filesystem,
            "credentials": {
                "files": [{"path": path, "mode": "deny"} for path in SECRET_FILES],
                "envVars": denied_variables(keys),
            },
        }
    }


def run_settings(  # noqa: PLR0913  # the inputs of one run's settings, named
    *,
    state: list[str],
    hooks: dict[str, Any] | None,
    sandbox: bool,
    kept: list[str],
    locks: list[str],
    keys: list[str],
    readable: Sequence[str] = (),
) -> str:
    """The `--settings` JSON text: hooks, sandbox (unless off), and the denied files.

    Turning the sandbox off drops its block and keeps the denies.
    """
    settings = dict(hooks or {})
    permissions = settings.get("permissions")
    permissions = dict(permissions) if isinstance(permissions, dict) else {}
    permissions["deny"] = denied_files(state, kept, readable=readable)
    # The board's own MCP tools (write_document, ...) never wait on the owner.
    allowed = [rule for rule in permissions.get("allow", []) if rule != OWN_TOOLS]
    permissions["allow"] = [*allowed, OWN_TOOLS]
    settings["permissions"] = permissions
    if sandbox:
        settings.update(sandbox_settings(state, kept, locks, keys, readable))
    return json.dumps(settings)

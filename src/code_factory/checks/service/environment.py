"""Read-only preflight for a clean checkout on this Factory."""

import asyncio
from collections.abc import Mapping
from pathlib import Path

from code_factory.checks.adapters.container import DEFAULT_ENGINE
from code_factory.checks.adapters.policy import CheckPolicy
from code_factory.checks.models import (
    Containment,
    EnvironmentReport,
    ProjectTools,
    Recommendation,
    Scope,
)
from code_factory.checks.rules.environment import dependency_advice, tools_for
from code_factory.checks.service.config import RunConfig
from code_factory.platform.programs import find_pinned_node, find_program


def requirements(
    config: RunConfig,
    proposal: Recommendation | None,
    projects: tuple[ProjectTools, ...],
    files: dict[str, int],
) -> tuple[dict[str, str], list[str]]:
    """Select host tools for the proposed setup or current local settings."""
    setup = config.setup.command if config.setup else None
    main = config.commands[Scope.FULL]
    if proposal is not None:
        setup, main = proposal.setup_command, proposal.main_command
    advice = dependency_advice(projects, files, proposal, setup)
    programs = {"git": "git"}
    if config.containment() is Containment.CONTAINER:
        programs["container engine"] = config.spec.engine or DEFAULT_ENGINE
        advice.append(
            "Verify tools and dependencies inside the checks image. Only host tools are checked."
        )
        main = None
    if config.sandboxed and (setup is not None or main is not None):
        programs["srt"] = "srt"
    for command in (setup, main):
        if command is None:
            continue
        tools, custom = tools_for(command)
        programs.update({tool: tool for tool in tools})
        if custom:
            advice.append("Custom commands may need additional tools. Verify in a clean checkout.")
    return programs, advice


async def inspect_environment(
    repository: str,
    policy: CheckPolicy,
    sandbox_program: str,
    required: tuple[dict[str, str], list[str]],
    tracked: Mapping[str, Path] | None = None,
) -> EnvironmentReport:
    """Use the same trusted folders and Node version selection as the checks runner."""
    programs, advice = required
    if "srt" in programs:
        programs["srt"] = sandbox_program
    places, pin = await policy.inspection(repository, tracked)
    pinned = await find_pinned_node(pin, places)
    if pin is not None and pinned is None and "node" in programs:
        advice.append(
            "The .nvmrc pin could not be resolved. Check the Node version on the Factory PATH."
        )
    resolved = await asyncio.gather(
        *(
            find_program(name, places, pinned=None if label == "container engine" else pinned)
            for label, name in programs.items()
        )
    )
    names = dict(zip(programs, resolved, strict=True))
    return EnvironmentReport(
        found=tuple(sorted(key for key, path in names.items() if path is not None)),
        missing=tuple(sorted(key for key, path in names.items() if path is None)),
        advice=tuple(dict.fromkeys(advice)),
    )

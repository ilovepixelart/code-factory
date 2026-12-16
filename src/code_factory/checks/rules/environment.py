"""Identify known tool invocations without evaluating commands or exposing arguments."""

from pathlib import PurePosixPath

from code_factory.checks.models import ProjectTools, Recommendation

_NODE = {"npm", "pnpm", "yarn"}
_KNOWN = _NODE | {
    "node",
    "bun",
    "pytest",
    "ruff",
    "uv",
    "python",
    "python3",
    "pip",
    "cargo",
    "rustc",
    "go",
    "make",
    "bash",
    "sh",
    "git",
    "docker",
    "podman",
}
_REGISTRY_FILES = (".npmrc", ".yarnrc.yml", "pnpm-workspace.yaml")


def tools_for(command: str) -> tuple[set[str], bool]:
    """Recognize simple commands, leaving custom scripts and shell expressions unverified."""
    tools = set()
    custom = False
    for step in command.split("&&"):
        words = step.strip().removeprefix("GOCACHE=$PWD/.cache/go-build ").split()
        if not words or words[0] == "cd":
            continue
        name = words[0]
        if name not in _KNOWN:
            custom = True
            continue
        tools.add(name)
        if name in _NODE:
            tools.add("node")
        if name == "cargo":
            tools.add("rustc")
    return tools, custom


def dependency_advice(
    projects: tuple[ProjectTools, ...],
    files: dict[str, int],
    proposal: Recommendation | None,
    setup: str | None,
) -> list[str]:
    """Use committed filenames and package declarations. Never open registry files."""
    advice = []
    selected = [p for p in projects if proposal is None or p.manifest == proposal.manifest]
    node = [p for p in selected if "Node.js" in p.stack]
    if setup is None and any(p.declares_packages for p in node):
        advice.append(
            "Node packages are declared without a setup step. Ensure the check installs "
            "dependencies or configure [agents] setup for a clean checkout."
        )
    if setup is None and any("Python" in p.stack and p.declares_packages for p in selected):
        advice.append(
            "Python dependencies are declared without a setup step. Confirm that "
            "your check prepares its environment or configure [agents] setup."
        )
    folders = {PurePosixPath(p.manifest).parent for p in node}
    if node and any(
        str(folder / file) in files
        for folder in {*folders, PurePosixPath(".")}
        for file in _REGISTRY_FILES
    ):
        advice.append(
            "Package configuration detected. For private packages, verify registry "
            "access and authentication or prepare an offline store. Sandbox setup "
            "cannot rely on shell tokens or your home .npmrc."
        )
    return advice

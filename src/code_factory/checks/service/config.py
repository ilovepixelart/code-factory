"""What a repository's configuration says of one run."""

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from code_factory.checks.adapters import ContainerSpec, Setup
from code_factory.checks.models import Containment, Scope
from code_factory.platform.errors import BadRequestError

if TYPE_CHECKING:  # the models module is not a layer another module may import at run time
    from code_factory.settings.models.config import AgentsTable, ChecksTable, RepositoryConfig

DEFAULT_SETUP_LIMIT_S = 600
_MISSING = {
    Scope.REACHED: "no checks command in repository settings",
    Scope.FAST: "no [checks] fast command in repository settings",
    Scope.FULL: "no [checks] main command in repository settings",
}


@dataclass(frozen=True)
class RunConfig:
    """The settings one run reads, with the defaults the checks module owns."""

    commands: dict[Scope, str | None]
    timeout: int | None
    spec: ContainerSpec
    containerised: bool
    slots: int
    sandboxed: bool
    setup: Setup | None
    verify: str | None
    watch_days: int | None

    formatter: str | None = None
    quality: str = ""
    node_heap_mib: int | None = None

    def main_revision(self) -> str:
        """Hash only settings affecting main. Never store the commands or mounts."""
        main = self.launch_command(Scope.FULL) if self.commands[Scope.FULL] is not None else None
        inputs = (main, self.setup, self.timeout, self.spec, self.sandboxed)
        return hashlib.sha256(repr(inputs).encode()).hexdigest()

    def command(self, scope: Scope) -> str:
        """The command of `scope`; `BadRequestError` names the key that is missing."""
        found = self.commands[scope]
        if found is None:
            raise BadRequestError(_MISSING[scope])
        return found

    def launch_command(self, scope: Scope) -> str:
        """Apply process settings after sealed blueprint commands have been compared."""
        command = self.command(scope)
        if self.node_heap_mib is None:
            return command
        option = f"--max-old-space-size={self.node_heap_mib}"
        return 'export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }' + option + '"\n' + command

    def containment(self) -> Containment:
        """How a checks run is kept from the machine."""
        if not self.sandboxed:
            return Containment.NONE
        return Containment.CONTAINER if self.containerised else Containment.SRT


def _setup_of(agents: AgentsTable | None) -> Setup | None:
    """The setup command of `[agents]` with its time limit; None when it has none."""
    if agents is None or agents.setup is None:
        return None
    limit = agents.setup_timeout if agents.setup_timeout is not None else DEFAULT_SETUP_LIMIT_S
    return Setup(command=agents.setup, limit_s=float(limit))


def _step(name: str, command: str) -> str:
    """A subshell isolates cwd and exit. Preserve the status and the gate log grammar."""
    return (
        f"echo 'gate: quality-{name} starts'\n(\n{command}\n)\n"
        'rc=$?\nif [ "$rc" -ne 0 ]; then\n'
        f'  echo "gate: quality-{name} failed (exit $rc)"\n'
        '  exit "$rc"\nfi'
    )


def _gate(config: RepositoryConfig) -> tuple[str | None, str]:
    checks = config.checks
    if not checks:
        return None, ""
    if not any(
        (checks.format, checks.format_check, checks.lint, checks.typecheck, checks.coverage)
    ):
        return checks.command, ""
    steps = [
        ("format", checks.format_check),
        ("lint", checks.lint),
        ("typecheck", checks.typecheck),
        ("tests", checks.command),
        ("coverage", checks.coverage),
    ]
    command = "\n".join(_step(name, cmd) for name, cmd in steps if cmd is not None)
    revision = hashlib.sha256(f"{checks.format or ''}\0{command}".encode()).hexdigest()
    return command, revision


def _container_spec(checks: ChecksTable | None) -> ContainerSpec:
    if checks is None:
        return ContainerSpec()
    return ContainerSpec(
        engine=checks.container_engine,
        image=checks.container,
        file=checks.container_file,
        mounts=tuple(checks.container_mounts or ()),
    )


def run_config(config: RepositoryConfig) -> RunConfig:
    """`config` read for a run."""
    checks, agents, release = config.checks, config.agents, config.release
    spec = _container_spec(checks)
    command, revision = _gate(config)
    return RunConfig(
        formatter=checks.format if checks else None,
        quality=revision,
        commands={
            Scope.REACHED: command,
            Scope.FAST: checks.fast if checks else None,
            Scope.FULL: checks.main if checks else None,
        },
        timeout=checks.timeout if checks else None,
        node_heap_mib=checks.node_heap_mib if checks else None,
        spec=spec,
        containerised=spec.image is not None or spec.file is not None,
        slots=checks.container_slots if checks and checks.container_slots is not None else 1,
        sandboxed=agents is None or agents.sandbox is not False,
        setup=_setup_of(agents),
        verify=release.verify if release else None,
        watch_days=release.watch_days if release else None,
    )

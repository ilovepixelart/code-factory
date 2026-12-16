"""Read-only preflight recognizes executable names and package metadata, never script bodies."""

import pytest

from code_factory.checks.rules.discovery import inspect_project
from code_factory.checks.rules.environment import dependency_advice, tools_for
from code_factory.checks.rules.recommendations import recommend


@pytest.mark.parametrize(
    ("command", "tools"),
    [
        ("cd ./web && npm run check", {"node", "npm"}),
        ("pnpm install --frozen-lockfile", {"pnpm", "node"}),
        ("bun run test", {"bun"}),
        ("cargo test", {"cargo", "rustc"}),
        ("GOCACHE=$PWD/.cache/go-build go test ./...", {"go"}),
        ("uv run --frozen pytest", {"uv"}),
        ("ruff check . && pytest", {"pytest", "ruff"}),
    ],
)
def test_known_invocations(command: str, tools: set[str]) -> None:
    assert tools_for(command) == (tools, False)


def test_custom_commands_do_not_become_program_paths() -> None:
    assert tools_for("/private/bin/custom --private && ./ci.sh") == (set(), True)


def test_package_advice_is_scoped_to_the_recommendation() -> None:
    files = {"web/.npmrc": 1, "web/pnpm-lock.yaml": 1}
    web = inspect_project(
        "web/package.json", '{"dependencies":{"lib":"1"},"scripts":{"test":"run"}}', files
    )
    api = inspect_project(
        "api/pyproject.toml", '[project]\ndependencies=["lib"]\n[tool.pytest.ini_options]', files
    )
    projects = (api, web)
    proposal = recommend(projects, files, "Python")
    assert proposal is not None
    notes = dependency_advice(projects, files, proposal, None)
    assert len(notes) == 1
    assert "Python dependencies" in notes[0]
    proposal = recommend(projects, files, "TypeScript")
    assert proposal is not None
    notes = dependency_advice(projects, files, proposal, proposal.setup_command)
    assert len(notes) == 1
    assert "registry" in notes[0]

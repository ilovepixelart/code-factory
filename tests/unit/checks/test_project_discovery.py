"""Read-only project suggestions depend on local evidence."""

import tomllib

import pytest

from code_factory.checks.rules.discovery import (
    ci_systems,
    inspect_project,
    manifests,
    primary_language,
    skill_count,
)
from code_factory.checks.rules.recommendations import recommend


def test_project_order_and_evidence() -> None:
    files = dict.fromkeys(
        (
            "a/b/go.mod",
            "vendor/go.mod",
            "web/static/lib/package.json",
            "Cargo.toml",
            "web/package.json",
            "node_modules/package.json",
            ".gitlab-ci.yml",
            "azure-pipelines.yaml",
            ".claude/skills/frontend/SKILL.md",
            "other/SKILL.md",
        ),
        1,
    )
    assert manifests(files) == ["Cargo.toml", "web/package.json", "a/b/go.mod"]
    assert skill_count(files) == 1
    assert ci_systems(files) == ("GitLab CI", "Azure Pipelines")
    assert inspect_project("Cargo.toml", None, files).commands == ("cargo test",)
    assert inspect_project("a/b/go.mod", None, files).commands == (
        "GOCACHE=$PWD/.cache/go-build go test ./...",
    )


def test_only_known_script_names_are_suggested() -> None:
    text = '{"packageManager":"pnpm@10","devDependencies":{"vue":"3","vitest":"4"},'
    text += '"scripts":{"test":"private","lint":"","deploy":"secret"}}'
    project = inspect_project("web/package.json", text, {"yarn.lock": 1})
    assert project.stack == ("Node.js", "Vue", "Vitest")
    assert project.commands == ("pnpm run test",)
    assert not project.warning


@pytest.mark.parametrize(
    "text", ["[]", "{", None, '{"packageManager":"unknown"}', '{"packageManager":"npm"}']
)
def test_uncertain_manager_never_suggests_commands(text: str | None) -> None:
    project = inspect_project("package.json", text, {"yarn.lock": 1})
    assert project.warning
    assert not project.commands


def test_missing_lock_and_python_config() -> None:
    assert inspect_project("package.json", "{}", {}).warning
    assert inspect_project("pyproject.toml", "tool=1", {}).warning
    project = inspect_project(
        "pyproject.toml", "[tool.ruff]\n[tool.pytest.ini_options]", {"uv.lock": 1}
    )
    assert project.commands == ("uv run --frozen ruff check .", "uv run --frozen pytest")


def test_language_is_by_source_bytes_excluding_generated_files() -> None:
    files = {
        "app.ts": 4,
        "component.tsx": 3,
        "main.py": 6,
        "vendor/lib.rs": 100,
        "gen.d.ts": 999,
        "assets/app.min.js": 999,
        "helpers.generated.js": 900,
        "README.md": 1000,
    }
    assert primary_language(files) == "TypeScript"
    assert primary_language({"a.go": 4, "b.rs": 4}) is None
    assert primary_language({"a.py": 0}) is None


def test_recommendations_follow_stack_and_project_lock() -> None:
    files = {"web/pnpm-lock.yaml": 1, "uv.lock": 1}
    node = inspect_project(
        "web/package.json", '{"scripts":{"check":"whatever","test":"private"}}', files
    )
    python = inspect_project("pyproject.toml", "[tool.pytest.ini_options]\n[tool.ruff]", files)
    projects = (python, node)
    web = recommend(projects, files, "Vue")
    assert web is not None
    assert tomllib.loads(web.config) == {
        "checks": {"command": "cd ./web && pnpm run test", "main": "cd ./web && pnpm run check"},
        "agents": {"setup": "cd ./web && pnpm install --frozen-lockfile"},
    }
    backend = recommend(projects, files, "Python")
    assert backend is not None
    assert tomllib.loads(backend.config)["agents"]["setup"] == "uv sync --frozen"
    assert recommend(projects, files, "Java") is None


def test_no_arbitrary_path_or_ambiguous_project_selected() -> None:
    projects = tuple(
        inspect_project(f"{name}/go.mod", None, {}) for name in ("a", "b", "x;echo", "café")
    )
    assert recommend(projects, {}, "Go") is None
    assert recommend(projects[2:3], {}, "Go") is None
    assert recommend(projects[3:], {}, "Go") is None
    assert recommend(projects[:1], {}, "Go") is not None
    assert recommend((inspect_project("pyproject.toml", "", {}),), {}, None) is None
    assert recommend((inspect_project("package.json", "{}", {}),), {}, None) is None

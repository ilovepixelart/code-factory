"""Install a scoped package after removing all registry access."""

import os
import shutil
from pathlib import Path

import anyio

from code_factory.agents.rules.srt import tree_settings
from code_factory.checks.adapters.seed import setup_command
from private_registry import NAME, SOURCE, fetch


async def test_private_package_installs_offline_after_revoking_registry_access(
    tmp_path: Path,
) -> None:
    state, tree, scratch = tmp_path / "state", tmp_path / "trusted", tmp_path / "scratch"
    tree.mkdir()
    scratch.mkdir()
    await anyio.to_thread.run_sync(fetch, tmp_path, tree, state)
    for ticket in ("CF-1", "CF-2", ""):
        clone = tmp_path / f"clone {ticket or 'snapshot'}"
        shutil.copytree(tree, clone)
        rules = tree_settings(
            state=[str(state)],
            home=str(state),
            tree=str(clone),
            log=str(tmp_path / "log"),
            scratch=str(scratch),
            keys=[],
            hosts=[],
            denied=[],
        )
        config = tmp_path / "srt.json"
        config.write_text(rules)
        install = "pnpm install --offline --frozen-lockfile"
        async with setup_command(state, "trial", clone, install, ticket=ticket) as command:
            result = await anyio.run_process(
                ["srt", "--settings", str(config), "-c", command],
                env={
                    "PATH": os.environ["PATH"],
                    "HOME": os.environ["HOME"],
                    "CLAUDE_CODE_TMPDIR": str(scratch),
                    "XDG_RUNTIME_DIR": str(scratch),
                },
                cwd=clone,
                check=False,
            )
            assert result.returncode == 0, result.stderr
        assert (clone / "node_modules" / NAME / "index.js").read_bytes() == SOURCE
        assert not list(clone.glob(".factory-offline-*"))

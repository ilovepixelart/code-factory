"""Fetch a trusted checkout's locked packages once, outside the board and its agents."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from code_factory.checks.adapters.seed import seed_path
from code_factory.platform.config import load_settings


def prepare(state: Path, repository: str, checkout: Path) -> Path:
    """Publish only a successful fetch. Never pass the board a token, npmrc or working copy."""
    with tempfile.TemporaryDirectory() as temporary:
        tree = Path(temporary)
        shutil.copyfile(checkout / "pnpm-lock.yaml", tree / "pnpm-lock.yaml")
        workspace = checkout / "pnpm-workspace.yaml"
        if workspace.is_file():
            shutil.copyfile(workspace, tree / workspace.name)
        # pnpm verifies patch files relative to the lockfile, even during fetch.
        patches = checkout / "patches"
        if patches.is_dir() and not patches.is_symlink():
            for patch in patches.glob("*.patch"):
                if patch.is_file() and not patch.is_symlink():
                    (tree / "patches").mkdir(exist_ok=True)
                    shutil.copyfile(patch, tree / "patches" / patch.name)
        target = seed_path(state, repository, tree)
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=target.parent) as staging:
            data = Path(staging) / "data"
            metadata = data / "metadata"
            metadata.mkdir(parents=True, mode=0o700)
            store = data / "store"
            subprocess.run(  # noqa: S603
                ["pnpm", "fetch", "--ignore-pnpmfile", "--store-dir", str(store)],  # noqa: S607
                cwd=tree,
                env={
                    **os.environ,
                    "pnpm_config_cache_dir": str(metadata),
                    "npm_config_cache_dir": str(metadata),
                    "pnpm_config_ignore_scripts": "true",
                    "npm_config_ignore_scripts": "true",
                },
                timeout=1800,
                check=True,
            )
            for links in store.glob("v*/links"):
                shutil.rmtree(links)
            data.rename(target)
        return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", help="Registered Factory repository name")
    parser.add_argument(
        "checkout", type=Path, help="Trusted checkout with a reviewed pnpm lockfile"
    )
    parser.add_argument("--state-dir", type=Path, help="Use the running board's state directory")
    args = parser.parse_args()
    state_dir = args.state_dir or load_settings(database=False).state_dir
    print(prepare(state_dir.resolve(), args.repository, args.checkout.resolve()))

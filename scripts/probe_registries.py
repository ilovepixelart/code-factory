"""Check HTTPS through setup's srt policy without contacting a private package or using tokens."""

import os
import subprocess
import tempfile
from pathlib import Path

from code_factory.agents.rules.places import allowed_domains
from code_factory.agents.rules.srt import tree_settings

HOSTS = ("registry.npmjs.org", "npm.pkg.github.com", "npm.fontawesome.com")
PROBE = (
    "for host in "
    + " ".join(HOSTS)
    + r"""; do
    printf '%s ' "$host"
    curl -q -sS -I --max-time 12 --output /dev/null \
        --write-out 'CONNECT=%{http_connect} HTTPS=%{http_code}\n' "https://$host/" || :
done
"""
)


def main() -> int:
    """Report status codes only. A registry outage must not gate unrelated changes."""
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        tree, scratch, state = base / "tree", base / "tmp", base / "state"
        for path in (tree, scratch, state):
            path.mkdir()
        rules = tree_settings(
            state=[str(state)],
            home=str(state),
            tree=str(tree),
            log=str(base / "setup.log"),
            scratch=str(scratch),
            keys=[],
            denied=[],
            hosts=allowed_domains([f"{host}:443" for host in HOSTS]),
        )
        config = base / "settings.json"
        config.write_text(rules)
        env = {name: os.environ[name] for name in ("PATH", "HOME", "USER") if name in os.environ}
        env.update(CLAUDE_CODE_TMPDIR=str(scratch), XDG_RUNTIME_DIR=str(scratch))
        result = subprocess.run(  # noqa: S603
            ["srt", "--settings", str(config), "-c", PROBE],  # noqa: S607
            cwd=tree,
            env=env,
            timeout=55,
            check=False,
        )
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

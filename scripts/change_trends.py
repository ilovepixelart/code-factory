"""Summarize weekly change size, spread and churn on the current Git branch."""

import argparse
import json
import statistics
import subprocess
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def trends(log: bytes) -> list[dict[str, Any]]:
    """Parse NUL-separated numstat. Each first-parent integration contributes once."""
    weeks: dict[str, list[dict[str, int | None]]] = defaultdict(list)
    change: dict[str, int | None] = {}
    for raw in log.split(b"\0"):
        if not raw:
            continue
        if raw.isdigit():
            week = datetime.fromtimestamp(int(raw), UTC).strftime("%G-W%V")
            change = {}
            weeks[week].append(change)
            continue
        added, removed, path = raw.lstrip(b"\n").split(b"\t", 2)
        name = path.decode("utf-8", "surrogateescape")
        change[name] = None if b"-" in (added, removed) else int(added) + int(removed)
    return [{"week": key, **_summary(rows)} for key, rows in sorted(weeks.items())]


def _summary(rows: list[dict[str, int | None]]) -> dict[str, Any]:
    touches: Counter[str] = Counter()
    churn: Counter[str] = Counter()
    sizes = []
    spread = []
    binary = 0
    for row in rows:
        touches.update(row.keys())
        spread.append(len({Path(file).parent for file in row}))
        sizes.append(len(row))
        for name, count in row.items():
            if count is None:
                binary += 1
            else:
                churn[name] += count
    return {
        "integrations": len(rows),
        "distinct_files": len(touches),
        "median_files": statistics.median(sizes),
        "median_directories": statistics.median(spread),
        "text_lines_changed": churn.total(),
        "binary_touches": binary,
        "revisited_files": sum(count > 1 for count in touches.values()),
        "frequent_files": [
            {"path": name, "touches": touches[name], "text_lines_changed": churn[name]}
            for name in sorted(touches, key=lambda n: (-touches[n], -churn[n], n))[:10]
        ],
    }


def main() -> None:
    """Use each merge's diff against its first parent to avoid counting branch commits twice."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--days", type=int, default=90)
    args = parser.parse_args()
    if args.days <= 0:
        parser.error("--days must be positive")
    data = subprocess.check_output(  # noqa: S603  # fixed arguments without a shell
        [  # noqa: S607  # Git on PATH
            "git",
            "log",
            "--first-parent",
            "--format=%x00%ct",
            "--numstat",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "-z",
            f"--since={args.days} days ago",
            "HEAD",
            "--",
        ],
        cwd=args.repository,
    )
    print(json.dumps(trends(data), indent=2))


if __name__ == "__main__":
    main()

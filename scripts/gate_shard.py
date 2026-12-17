"""Print the test files of one shard of a test folder, for CI jobs that run a suite in parts.

All jobs use the same snapshot of timings from a successful main run. The snapshot
can only influence ordering and assignment, never which files run. Without history,
stable path hashing preserves the original partition.
"""

import argparse
import json
import os
import re
import sys
import zlib
from pathlib import Path
from statistics import median_low

MAX_FILE_MS = 86_400_000
SHARD = re.compile(r"([1-9][0-9]*)/([1-9][0-9]*)")


def shard_of(path: str, count: int) -> int:
    """The 1-based shard of `count` that the test file `path` belongs to."""
    return zlib.crc32(path.encode()) % count + 1


def assignments(files: list[str], count: int, history: str) -> dict[str, int]:
    """Place slow files first on the least loaded shard; estimate new files by the median."""
    try:
        raw = json.loads(history) if history else {}
    except ValueError, RecursionError:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    weights = {
        path: ms for path in files if type(ms := raw.get(path)) is int and 0 < ms <= MAX_FILE_MS
    }
    if not weights:
        return {path: shard_of(path, count) for path in files}
    default = median_low(list(weights.values()))
    loads = [0] * min(count, len(files))
    plan = {}
    for path in sorted(files, key=lambda p: (-weights.get(p, default), p)):
        slot = min(range(len(loads)), key=loads.__getitem__)
        plan[path] = slot + 1
        loads[slot] += weights.get(path, default)
    return plan


def main() -> int:
    """Print one test file per line, sorted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("shard", help="INDEX/COUNT, such as 1/2")
    args = parser.parse_args()
    found = SHARD.fullmatch(args.shard)
    if found is None or int(found[1]) > int(found[2]):
        parser.error(f"the shard is INDEX/COUNT with 1 <= INDEX <= COUNT, not {args.shard!r}")
    index, count = int(found[1]), int(found[2])
    files = sorted(str(p) for p in args.folder.rglob("test_*.py") if p.is_file())
    if not files:
        parser.error(f"no test files found under {args.folder}")
    plan = assignments(files, count, os.getenv("CODE_FACTORY_SHARD_TIMES", ""))
    sys.stdout.writelines(f"{path}\n" for path in files if plan[path] == index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

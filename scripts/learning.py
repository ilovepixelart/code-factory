"""Conservative review suggestions for comparable first Build prompts."""

from collections import defaultdict
from math import sqrt
from typing import Any

type Row = dict[str, Any]
MIN_VERDICTS = 20
MAX_UNKNOWN = 0.2
DIMENSIONS = (
    "repository",
    "category",
    "agent",
    "model",
    "runtime",
    "context_version",
    "memory_version",
)
METRICS = (
    "runs",
    "passed",
    "failed",
    "unknown",
    "pass_rate",
    "median_prompt_bytes",
    "guidance_measured",
    "median_guidance_bytes",
    "median_run_tokens",
    "median_input_tokens",
    "inputs_recorded",
    "median_usd",
    "median_seconds",
    "priced",
    "estimated",
)


def interval(row: Row) -> tuple[float, float]:
    """Wilson score interval for a decisive pass, with 95 percent nominal coverage."""
    n = int(row["passed"]) + int(row["failed"])
    p = int(row["passed"]) / n
    z = 1.96
    center = p + z * z / (2 * n)
    radius = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    scale = 1 + z * z / n
    return (center - radius) / scale, (center + radius) / scale


def advice(before: Row, after: Row) -> str:
    """Keep insufficient, conflicting and incomplete results out of promotion decisions."""
    if any(
        r["passed"] + r["failed"] < MIN_VERDICTS or r["unknown"] / r["runs"] > MAX_UNKNOWN
        for r in (before, after)
    ):
        return "collect more verified results"
    old_low, old_high = interval(before)
    new_low, new_high = interval(after)
    if new_high < old_low:
        return "investigate regression before further use"
    if new_low <= old_high:
        return "inconclusive"
    if any(
        r["priced"] != r["runs"] or r["estimated"] or r["timed"] != r["runs"]
        for r in (before, after)
    ):
        return "verify cost and duration"
    if any(after[m] > before[m] for m in ("median_usd", "median_seconds")):
        return "review quality and cost tradeoff"
    return _input_advice(before, after)


def _input_advice(before: Row, after: Row) -> str:
    if any(r.get("inputs_recorded") != r["runs"] for r in (before, after)):
        return "verify input usage"
    if after["median_input_tokens"] > before["median_input_tokens"]:
        return "review increased input context"
    return "review for promotion"


def _excluded(row: Row) -> str | None:
    if not row.get("template") or row["template"] == "unknown":
        return "unknown_template"
    if row["template"] == "custom":
        return "custom_template"
    if row.get("context_version") in (None, "", "unknown"):
        return "missing_context"
    if row.get("memory_version") in (None, "", "unknown"):
        return "missing_memory"
    if any(not row.get(k) or row[k] == "unknown" for k in DIMENSIONS):
        return "missing_identity"
    return None


def comparisons(rows: list[Row], versions: tuple[str, str]) -> list[Row]:
    """Compare only first builds with fully identified launch conditions."""
    groups: dict[tuple[str, ...], dict[str, Row]] = defaultdict(dict)
    for row in rows:
        if row["stage"] != "build" or row["attempt"] != "first" or _excluded(row) is not None:
            continue
        if row["template"] in versions:
            key = tuple(row[k] for k in DIMENSIONS)
            groups[key][row["template"]] = row
    result = []
    for key, group in sorted(groups.items()):
        if not all(version in group for version in versions):
            continue
        before, after = (group[v] for v in versions)
        result.append(
            {
                **dict(zip(DIMENSIONS, key, strict=True)),
                "baseline": {k: before.get(k) for k in METRICS},
                "candidate": {k: after.get(k) for k in METRICS},
                "suggestion": advice(before, after),
            }
        )
    return result


def memory_reviews(snapshots: list[Row]) -> list[Row]:
    """Surface identical emitted lines and mixed versions without retaining their text."""
    contents: dict[tuple[str, str], set[str]] = defaultdict(set)
    versions: dict[tuple[str, str], set[str]] = defaultdict(set)
    duplicates: dict[tuple[str, str], int] = defaultdict(int)
    for snapshot in snapshots:
        repo = snapshot["ticket"]["repository"]
        for event in snapshot.get("context_receipts", []):
            if event["kind"] != "context_formatted":
                continue
            seen = set()
            for entry in event["data"].get("emitted", []):
                digest = entry.get("digest")
                if not digest:
                    continue
                key = (repo, digest)
                contents[key].add(entry["id"])
                versions[repo, entry["id"]].add(digest)
                if digest in seen:
                    duplicates[key] += 1
                seen.add(digest)
    reviews = [
        {
            "repository": repo,
            "entries": sorted(ids),
            "extra_emissions": duplicates[repo, digest],
            "suggestion": "review duplicate content",
        }
        for (repo, digest), ids in sorted(contents.items())
        if len(ids) > 1 and duplicates[repo, digest]
    ]
    reviews.extend(
        {
            "repository": repo,
            "entries": [entry],
            "versions": len(digests),
            "suggestion": "separate versions before evaluating",
        }
        for (repo, entry), digests in sorted(versions.items())
        if len(digests) > 1
    )
    return reviews


def recommendations(rows: list[Row], candidate: str) -> list[Row]:
    """Compare the current built-in build with each known alternative in matched cohorts."""
    versions = sorted(
        {
            r["template"]
            for r in rows
            if r["stage"] == "build"
            and r["attempt"] == "first"
            and r["template"] not in ("custom", "unknown", candidate)
        }
    )
    return [
        {"baseline_version": version, "candidate_version": candidate, **match}
        for version in versions
        for match in comparisons(rows, (version, candidate))
    ]


def prompt_coverage(rows: list[Row], candidate: str) -> dict[str, int]:
    """Partition first builds by the earliest missing comparison requirement."""
    counts = dict.fromkeys(
        (
            "unknown_template",
            "custom_template",
            "missing_context",
            "missing_memory",
            "missing_identity",
            "current",
            "other",
        ),
        0,
    )
    for row in rows:
        if row["stage"] != "build" or row["attempt"] != "first":
            continue
        reason = _excluded(row) or ("current" if row["template"] == candidate else "other")
        counts[reason] += row["runs"]
    return counts

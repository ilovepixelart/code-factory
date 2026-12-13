"""Counterbalanced offline trial of recovery with escalation off and on."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from gate_delta import git

NODE = "tests/e2e/platform/test_matched_recovery.py::test_matched_recovery"
LIMIT = 1_000_000


def attempt(root: Path, directory: Path, enabled: bool) -> dict[str, object]:
    """Never count a skipped, failed or absent observation as a verified merge."""
    node = f"{NODE}[{enabled}]"
    xml = directory / "trial.xml"
    run = subprocess.run(  # noqa: S603  # fixed pytest invocation
        [sys.executable, "-m", "pytest", "-q", "--no-cov", "--tb=short", f"--junitxml={xml}", node],
        cwd=root,
        timeout=180,
        check=False,
    )
    if xml.stat().st_size > LIMIT:
        raise ValueError("Oversized trial report")
    rows = ET.parse(xml).findall(".//testcase")  # noqa: S314  # bounded local report
    if len(rows) != 1 or rows[0].get("name") != node.split("::")[1]:
        raise ValueError("Expected one matching recovery observation")
    row = rows[0]
    passed = run.returncode == 0 and all(
        row.find(tag) is None for tag in ("failure", "error", "skipped")
    )
    evidence = {
        item.attrib["name"]: item.attrib["value"] for item in row.findall("properties/property")
    }
    return {
        "initial": evidence.get("initial"),
        "escalate": enabled,
        "verified_unattended_merge": passed
        and bool(evidence.get("merged_head"))
        and evidence.get("questions") == evidence.get("owner_restarts") == "0"
        and evidence.get("retry_agent") == ("second" if enabled else "first"),
        "seconds": float(row.attrib["time"]),
        "evidence": evidence,
        "retry_tokens": None,
        "cost": None,
    }


def pilot(root: Path, report: Path) -> int:
    """Keep failed observations in the denominator and check that both arms started alike."""
    revision = git("-C", str(root), "rev-parse", "HEAD").stdout.decode().strip()
    observations = []
    with report.open("x", encoding="utf-8") as stream:
        for pair, order in enumerate(((False, True), (True, False)), start=1):
            for enabled in order:
                try:
                    with tempfile.TemporaryDirectory() as folder:
                        row = attempt(root, Path(folder), enabled)
                except (
                    OSError,
                    subprocess.TimeoutExpired,
                    KeyError,
                    ET.ParseError,
                    ValueError,
                ) as error:
                    row = {
                        "escalate": enabled,
                        "initial": None,
                        "verified_unattended_merge": False,
                        "error": type(error).__name__,
                    }
                observations.append({"pair": pair, "case": "empty-build", **row})
        counts = {
            str(arm): sum(
                1
                for row in observations
                if row["escalate"] == arm and row["verified_unattended_merge"]
            )
            for arm in (False, True)
        }
        starts = {row["initial"] for row in observations}
        matched = len(starts) == 1 and None not in starts
        result = {
            "matched": matched,
            "revision": revision,
            "model": "simulated",
            "roster": ["first", "second", "checker"],
            "limits": "fixture defaults",
            "usage_missing": len(observations),
            "cost_per_verified_merge": None,
            "eligible_per_arm": len(observations) // 2,
            "verified_merges": counts,
            "observations": observations,
        }
        json.dump(result, stream, indent=2)
    return int(not matched or sum(counts.values()) != len(observations))

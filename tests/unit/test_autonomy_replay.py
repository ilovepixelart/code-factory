"""A replay cannot report success when selected tests did not execute."""

import json
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

from repo_files import ROOT


@pytest.mark.parametrize("defect", ["skipped", "error", "failure", "missing", "duplicate", "none"])
def test_replay_requires_each_selected_check_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    replay = runpy.run_path(str(ROOT / "scripts/autonomy_replay.py"))
    names = [node.split("::")[1] for group in replay["CASES"].values() for node in group]
    cases = [f'<testcase name="{name}" time="1"></testcase>' for name in names]
    if defect == "missing":
        cases.pop()
    elif defect == "duplicate":
        cases.append(cases[0])
    elif defect != "none":
        cases[0] = cases[0].replace("</testcase>", f"<{defect}/></testcase>")
    report = tmp_path / "trial.xml"
    report.write_text("<testsuite>" + "".join(cases) + "</testsuite>")
    results = replay["results"]
    if defect in {"missing", "duplicate"}:
        with pytest.raises(ValueError, match="Incomplete or duplicate"):
            results(report)
    else:
        times, _ = results(report)
        assert times[names[0]] == (1.0 if defect == "none" else None)


def test_failed_pair_stays_in_denominator_and_invalidates_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    pilot = runpy.run_path(str(ROOT / "scripts/paired_recovery.py"))["pilot"]
    order: list[bool] = []

    def simulate(_root: Path, _directory: Path, enabled: bool) -> dict[str, object]:
        order.append(enabled)
        if len(order) == 1:
            raise FileNotFoundError
        return {"initial": "base", "escalate": enabled, "verified_unattended_merge": True}

    monkeypatch.setitem(pilot.__globals__, "attempt", simulate)
    monkeypatch.setitem(pilot.__globals__, "git", lambda *_args: SimpleNamespace(stdout=b"head"))
    report = tmp_path / "results.json"
    assert pilot(tmp_path, report) == 1
    data = json.loads(report.read_text())
    assert order == [False, True, True, False]
    assert data["matched"] is False
    assert data["eligible_per_arm"] == 2
    assert data["verified_merges"] == {"False": 1, "True": 2}

"""The Git report works across languages and filenames, including binary changes."""

from pathlib import Path
from runpy import run_path

trends = run_path(str(Path(__file__).resolve().parents[3] / "scripts/change_trends.py"))["trends"]


def test_changes_group_by_utc_week_and_count_binary_spread_without_inventing_lines() -> None:
    assert trends(b"") == []
    old, new = trends(
        b"\x001700000000\x00\n1\t3\tsrc/pay.go\x00-\t-\tlogo.png\x00"
        b"\x001700000001\x00\n2\t0\tsrc/pay.go\x001\t1\tsrc/a\tb.js\x00"
        b"\x001701000000\x00\n4\t0\tlib/a.rb\x00"
    )
    assert old["integrations"] == 2
    assert old["binary_touches"] == 1
    assert old["text_lines_changed"] == 8
    assert old["revisited_files"] == 1
    assert old["median_directories"] == 1.5
    assert old["frequent_files"][0] == {"path": "src/pay.go", "touches": 2, "text_lines_changed": 6}
    assert new["distinct_files"] == 1

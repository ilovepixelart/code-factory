"""Prove named pytest checks are red for their expected reason and lock their source files."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from gate_delta import git, test_file

TIMEOUT = 120
MAX_REPORT_BYTES = 1_000_000


def source(node: str) -> str:
    """The relative tracked Python test file from a single pytest node ID."""
    path, separator, case = node.partition("::")
    file = PurePosixPath(path)
    if (
        not separator
        or not case
        or not path.endswith(".py")
        or not test_file(path)
        or file.is_absolute()
        or file.as_posix() != path
        or ".." in file.parts
        or path.startswith("-")
    ):
        msg = "name a repository-relative pytest node, such as tests/test_example.py::test_case"
        raise ValueError(msg)
    return path


def digest(data: bytes) -> str:
    """The content identifier recorded by the trusted runner."""
    return hashlib.sha256(data).hexdigest()


def manifest_checks(root: Path, manifest: Path) -> list[tuple[str, str]]:
    """Read the trusted runner's expected assertion checks."""
    if manifest.resolve().is_relative_to(root):
        msg = "keep the spec checks manifest outside the project checkout"
        raise ValueError(msg)
    with manifest.open("rb") as file:
        data = tomllib.load(file)
    entries = data.get("checks")
    if data.keys() != {"checks"} or not isinstance(entries, list) or not entries:
        msg = "the manifest must contain at least one [[checks]] entry"
        raise ValueError(msg)
    checks = []
    for number, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or entry.keys() != {"node", "reason"}:
            msg = f"checks[{number}] must contain node and reason"
            raise ValueError(msg)
        node, reason = entry["node"], entry["reason"]
        if not isinstance(node, str) or not isinstance(reason, str):
            msg = f"checks[{number}] must give node and reason as strings"
            raise TypeError(msg)
        checks.append((node, reason))
    return checks


def checked_file(root: Path, path: str) -> bytes:
    """Read a regular test file whose path traverses no link."""
    file = root / path
    if file.resolve() != file or not file.is_file():
        msg = f"locked file is missing or linked: {path}"
        raise ValueError(msg)
    return file.read_bytes()


def _case(node: str, expected_code: int) -> ET.Element | None:
    """Require one collected case with the requested process outcome."""
    with tempfile.TemporaryDirectory(prefix="code-factory-spec-check-") as directory:
        report = Path(directory) / "result.xml"
        result = subprocess.run(  # noqa: S603  # one validated node, no shell
            [sys.executable, "-m", "pytest", "-o", "addopts=", f"--junitxml={report}", "--", node],
            env={key: val for key, val in os.environ.items() if key != "PYTEST_ADDOPTS"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=TIMEOUT,
        )
        if (
            result.returncode != expected_code
            or not report.is_file()
            or report.stat().st_size > MAX_REPORT_BYTES
        ):
            return None
        xml = ET.parse(report)  # noqa: S314  # bounded report from the trusted spec checkout
        cases = xml.findall(".//testcase")
        if len(cases) != 1:
            return None
        return cases[0]


def expected_assertion(node: str, reason: str) -> bool:
    """Only a failure for the exact expected reason can seal a test."""
    case = _case(node, 1)
    if case is None:
        return False
    failure = case.find("failure")
    if failure is None or case.find("error") is not None or case.find("skipped") is not None:
        return False
    message = failure.get("message", "").partition("\n")[0]
    return message == f"AssertionError: {reason}"


def candidate_passes(node: str) -> bool:
    """A skipped, missing or errored regression case cannot count as a pass."""
    source(node)
    case = _case(node, 0)
    return case is not None and all(
        case.find(tag) is None for tag in ("failure", "error", "skipped")
    )


def prove(root: Path, checks: list[tuple[str, str]]) -> str | None:
    """Return the proof as JSON only after all named cases fail as expected."""
    head = git("rev-parse", "--verify", "HEAD").stdout.decode().strip()
    if git("diff", "--quiet", "--no-ext-diff", "--no-textconv", head, "--", check=False).returncode:
        msg = "commit the spec tests before running the expected-failure check"
        raise ValueError(msg)
    files: dict[str, str] = {}
    for node, reason in checks:
        path = source(node)
        if not reason.strip() or "\n" in reason or "\r" in reason:
            msg = "the expected assertion message must be one nonempty line"
            raise ValueError(msg)
        files[path] = digest(git("show", f"{head}:{path}").stdout)
    if any(digest(checked_file(root, path)) != value for path, value in files.items()):
        msg = "a named test file differs from the committed spec"
        raise ValueError(msg)
    for node, reason in checks:
        if not expected_assertion(node, reason):
            msg = f"Spec lock refused {node}. The expected assertion did not fail."
            print(msg, file=sys.stderr)
            return None
    if any(digest(checked_file(root, path)) != value for path, value in files.items()):
        msg = "a sealed test file changed while the expected-failure checks ran"
        raise ValueError(msg)
    return json.dumps({"commit": head, "nodes": [node for node, _ in checks], "files": files})


def seal(root: Path, receipt: Path, checks: list[tuple[str, str]]) -> int:
    """Write an owner receipt only after all named cases fail as expected."""
    where = receipt.resolve()
    if where.is_relative_to(root) or receipt.exists() or receipt.is_symlink():
        msg = "use a new receipt file outside the project checkout"
        raise ValueError(msg)
    proof = prove(root, checks)
    if proof is None:
        return 1
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=where.parent) as temporary:
        temporary.write(proof)
        temporary.flush()
        os.link(temporary.name, where)
    print(f"Locked test files in {where}.")
    return 0


def verify(root: Path, receipt: Path) -> int:
    """Refuse missing, moved or altered test files in the working tree or index."""
    if receipt.resolve().is_relative_to(root):
        msg = "the spec receipt belongs outside the project checkout"
        raise ValueError(msg)
    lock = json.loads(receipt.read_text(encoding="utf-8"))
    files = lock["files"]
    if (
        not isinstance(files, dict)
        or not files
        or set(files) != {source(node) for node in lock["nodes"]}
    ):
        msg = "the spec receipt has no matching file list"
        raise ValueError(msg)
    changed = []
    for path, expected in files.items():
        try:
            indexed = git("show", f":{path}", check=False)
            work = digest(checked_file(root, path))
        except OSError, ValueError:
            changed.append(path)
            continue
        if indexed.returncode or digest(indexed.stdout) != expected or work != expected:
            changed.append(path)
    for path in changed:
        print(f"Spec lock refused {path!r}. Restore the test file that was sealed.")
    return int(bool(changed))


def _check_inputs(parser: argparse.ArgumentParser) -> None:
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--check", nargs=2, metavar=("NODE", "REASON"), action="append")
    inputs.add_argument("--manifest", type=Path)


def main() -> int:
    """Prove expected failures, seal them, or verify an existing receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    sealing = actions.add_parser("seal")
    sealing.add_argument("receipt", type=Path)
    _check_inputs(sealing)
    _check_inputs(actions.add_parser("prove"))
    actions.add_parser("candidate").add_argument("nodes", nargs="+")
    actions.add_parser("verify").add_argument("receipt", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "candidate":
            for node in args.nodes:
                if not candidate_passes(node):
                    print(f"Regression case did not pass: {node!r}")
                    return 1
            return 0
        root = Path(git("rev-parse", "--show-toplevel").stdout.decode().strip()).resolve()
        receipt = args.receipt.absolute() if args.action != "prove" else None
        manifest = args.manifest.absolute() if args.action != "verify" and args.manifest else None
        os.chdir(root)
        if args.action == "verify" and receipt is not None:
            return verify(root, receipt)
        checks = manifest_checks(root, manifest) if manifest is not None else args.check
        if receipt is not None:
            return seal(root, receipt, checks)
        proof = prove(root, checks)
        if proof is None:
            return 1
        print(proof)
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        ET.ParseError,
    ) as error:
        parser.exit(2, f"Spec lock could not be checked: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

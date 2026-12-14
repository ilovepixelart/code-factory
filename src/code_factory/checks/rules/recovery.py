"""Only retry failures for which a second clean snapshot can supply new evidence."""

import re

from code_factory.checks.models import NO_VERDICT_CODES

_NETWORK = ("eai_again", "econnreset", "etimedout")
_ENVIRONMENT = (
    "oserror: [errno 28] no space left on device",
    "temporary failure in name resolution",
    "could not resolve host:",
)
_REGISTRY = ("npm err!", "npm error", "err_pnpm_fetch_", "err_pnpm_meta_fetch_fail")
_SERVER_ERROR = re.compile(r"\b50[234]\b")


def _infrastructure(line: str) -> bool:
    if any(message in line for message in _ENVIRONMENT):
        return True
    if not line.startswith(_REGISTRY):
        return False
    return any(code in line for code in _NETWORK) or (
        "http" in line and _SERVER_ERROR.search(line) is not None
    )


def failure_kind(code: int, text: str | None) -> str:
    """A hint, never a passing verdict. Unknown failures keep the code repair path."""
    if not code or code in NO_VERDICT_CODES:
        return ""
    lines = (text or "")[-16000:].casefold().splitlines()
    if any(_infrastructure(line.strip()) for line in lines):
        return "infrastructure"
    return "flaky" if any(line.startswith(("rerun ", "flaky ")) for line in lines) else "code"

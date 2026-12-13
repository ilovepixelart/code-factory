"""Check the public SonarCloud PR summary after the scanner has finished."""

import os
import sys
import time

import httpx

ATTEMPTS = 4
PROJECT = "ilovepixelart_code-factory"
SUMMARY = "https://sonarcloud.io/api/project_pull_requests/list"
CATEGORIES = ("bugs", "vulnerabilities", "codeSmells")


def check(payload: object, number: str, head: str) -> int:
    """Use one snapshot so a newer push cannot mix a commit with another scan's counts."""
    if not isinstance(payload, dict) or not isinstance(payload.get("pullRequests"), list):
        raise TypeError("missing SonarCloud PR list")
    for item in payload["pullRequests"]:
        if not isinstance(item, dict) or item.get("key") != number:
            continue
        commit = item.get("commit")
        if not isinstance(commit, dict) or commit.get("sha") != head:
            break
        status = item.get("status")
        if not isinstance(status, dict):
            raise TypeError("missing SonarCloud status")
        counts = [status.get(key) for key in CATEGORIES]
        if any(type(value) is not int or value < 0 for value in counts):
            raise ValueError("invalid SonarCloud issue counts")
        return sum(counts)
    raise ValueError(f"no SonarCloud analysis for PR {number} at {head}")


def main() -> int:
    """Retry brief API delays, but never accept missing evidence as zero findings."""
    number, head = os.environ["PR_NUMBER"], os.environ["PR_HEAD"]
    for attempt in range(ATTEMPTS):
        try:
            response = httpx.get(SUMMARY, params={"project": PROJECT}, timeout=15)
            response.raise_for_status()
            total = check(response.json(), number, head)
        except (httpx.HTTPError, TypeError, ValueError) as error:
            print(error, file=sys.stderr)
            if attempt + 1 < ATTEMPTS:
                time.sleep(5)
        else:
            print(f"SonarCloud reported {total} issues for PR {number} at {head}.")
            return int(total != 0)
    return 1


if __name__ == "__main__":
    sys.exit(main())

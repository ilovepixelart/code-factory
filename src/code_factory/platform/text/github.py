"""GitHub web addresses shared by delivery, metrics and memory."""


def github_web(remote: str) -> str | None:
    """The repository's address on GitHub from an ssh or https remote, `.git` stripped."""
    remote = remote.strip()
    for prefix in ("git@github.com:", "https://github.com/", "ssh://git@github.com/"):
        if remote.startswith(prefix):
            name = remote.removeprefix(prefix).removesuffix(".git")
            return f"https://github.com/{name}" if name else None
    return None

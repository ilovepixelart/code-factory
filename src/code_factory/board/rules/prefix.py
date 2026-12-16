"""Repository-specific labels for stable Factory ticket numbers."""

import re


def repository_prefix(name: str) -> str:
    """Use common client/server abbreviations, initials, or a short single name."""
    words = [match.group() for match in re.finditer(r"[A-Z][A-Z0-9]*", name.upper())]
    if not words:
        return "CF"
    if len(words) > 1:
        return "".join(word[0] for word in words)[:10]
    return {"FRONTEND": "FE", "BACKEND": "BE"}.get(words[0], words[0][:3])

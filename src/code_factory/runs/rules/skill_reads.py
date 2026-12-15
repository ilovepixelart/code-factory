"""Evidence of pinned skill read requests in runtime tool records."""

import json
import re
from collections.abc import Iterator
from typing import Any

from code_factory.runs.rules.guidance import SKILL

_PIN = re.compile(
    r"""(?:^|[;&|]\s*|-[lc]+\s+['"])git\s+show\s+['"]?([a-f0-9]{7,64}):([^\s;&|'"]+)"""
)
_MAX_REQUESTS = 64
_MAX_LENGTH = 400


def _claude_commands(blocks: list[Any]) -> Iterator[str]:
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        args = block.get("input")
        if block.get("name") != "Bash" or not isinstance(args, dict):
            continue
        command = args.get("command")
        if isinstance(command, str):
            yield command


def _commands(record: dict[str, Any]) -> Iterator[str]:
    if record.get("type") == "item.completed":
        item = record.get("item")
        if isinstance(item, dict) and item.get("type") == "command_execution":
            command = item.get("command")
            if isinstance(command, str):
                yield command
    if record.get("type") == "assistant":
        message = record.get("message")
        blocks = message.get("content") if isinstance(message, dict) else None
        if isinstance(blocks, list):
            yield from _claude_commands(blocks)


def _pinned_paths(command: str) -> Iterator[str]:
    for match in _PIN.finditer(command):
        if SKILL.fullmatch(match[2]):
            yield f"{match[1]}:{match[2]}"


def _requests(text: str) -> Iterator[str]:
    if "/SKILL.md" not in text:
        return
    for line in text.splitlines():
        if "/SKILL.md" not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError, RecursionError:
            continue
        if isinstance(record, dict):
            for command in _commands(record):
                yield from _pinned_paths(command)


def skill_requests(text: str) -> list[str]:
    """Keep bounded path and revision pairs. A command is no proof of successful use."""
    found: dict[str, None] = {}
    for request in _requests(text):
        if len(request) <= _MAX_LENGTH:
            found[request] = None
        if len(found) == _MAX_REQUESTS:
            break
    return list(found)

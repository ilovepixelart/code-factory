"""Merge only parsed TOML, preserving values and replacing lists as a unit."""

import json
from typing import Any

from code_factory.settings.models.errors import ConfigUnjudgedError
from code_factory.settings.rules.config import TomlError, model_findings, parse_toml


def _parse(text: str) -> dict[str, Any]:
    raw = parse_toml(text)
    if isinstance(raw, TomlError):
        raise ConfigUnjudgedError(f"Invalid repository TOML at line {raw.line}.")
    if problems := model_findings(raw):
        raise ConfigUnjudgedError(problems[0].message)
    return raw


def _value(value: object) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_value(k)} = {_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False).replace(chr(127), "\\u007f")


def overlay(base: str, local: str) -> tuple[str, list[str]]:
    """Apply table keys, replacing lists and individual setting values, never appending code."""
    merged = _parse(base)
    keys = []
    for section, fields in _parse(local).items():
        if isinstance(fields, dict):
            merged.setdefault(section, {}).update(fields)
            keys.extend(f"{section}.{name}" for name in fields)
        else:
            merged[section] = fields
            keys.append(section)
    lines = [f"{name} = []" for name, value in merged.items() if value == []]
    try:
        for name, fields in merged.items():
            for entry in fields if isinstance(fields, list) else [fields]:
                lines.append(f"[[{name}]]" if isinstance(fields, list) else f"[{name}]")
                lines.extend(f"{k} = {_value(v)}" for k, v in entry.items())
    except ValueError, TypeError, RecursionError:
        raise ConfigUnjudgedError("Invalid repository override value.") from None
    return "\n".join(lines), keys

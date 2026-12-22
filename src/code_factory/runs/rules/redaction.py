"""Credentials the run wrapper can redact without writing a second copy to disk."""

from collections.abc import Iterator, Mapping

_HEADERS = ("OTEL_EXPORTER_OTLP_LOGS_HEADERS", "OTEL_EXPORTER_OTLP_HEADERS")


def run_keys(env: Mapping[str, str]) -> Iterator[str]:
    """Match runtime and broker credentials even when printed without the variable name."""
    for name, value in env.items():
        if name.endswith(("_TOKEN", "_API_KEY", "_SECRET_ACCESS_KEY", "_PASSWORD", "_SECRET")):
            yield value
    for name in _HEADERS:
        for field in env.get(name, "").split(","):
            header, _, value = field.partition("=")
            if header.strip().casefold() == "x-code-factory-token":
                yield value.strip()

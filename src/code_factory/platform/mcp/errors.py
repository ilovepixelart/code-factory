"""Error answers for tools: a domain error is its sentence, anything else is masked.

FastMCP raises `ToolError` for every tool failure, masking the text of an unexpected exception
(`mask_error_details=True`) and chaining the original as the cause. A `CodeFactoryError` is
written to be read by the person (or model) that caused it, so it is unmasked here and carries
the same sentence the HTTP API gives. Arguments outside a tool's input schema are refused before
it runs, and the refusal names each argument and why instead of pydantic's report.
"""

from collections.abc import Collection
from difflib import get_close_matches
from typing import override

from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as ArgumentsError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from mcp import types
from pydantic import ValidationError

from code_factory.platform.errors import CodeFactoryError


def _where(location: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in location) or "arguments"


def _unknown_argument(name: str, fields: Collection[str]) -> str:
    if not fields:
        return f"unknown argument {name} (this tool takes no arguments)"
    matches = get_close_matches(name, fields, n=1, cutoff=0.75)
    hint = f"did you mean {matches[0]}?" if matches else "accepted: " + ", ".join(fields)
    return f"unknown argument {name} ({hint})"


def arguments_sentence(error: ValidationError, fields: Collection[str] | None = None) -> str:
    """Explain invalid arguments, suggesting only actual top-level parameters."""
    problems = []
    for issue in error.errors(include_input=False, include_context=False, include_url=False):
        location = issue["loc"]
        name = _where(location)
        if (
            issue["type"] == "unexpected_keyword_argument"
            and len(location) == 1
            and fields is not None
        ):
            problems.append(_unknown_argument(name, fields))
        else:
            message = issue["msg"]
            hint = ". Shorten this field and retry" if issue["type"] == "string_too_long" else ""
            problems.append(f"{name} {message[:1].lower()}{message[1:]}{hint}")
    return f"bad arguments: {'; '.join(problems)}. Call again within the tool's input schema."


class DomainErrors(Middleware):
    """Turns a masked `CodeFactoryError` back into a `ToolError` with its own sentence."""

    @override
    async def on_call_tool(
        self,
        context: MiddlewareContext[types.CallToolRequestParams],
        call_next: CallNext[types.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        """Call the tool; a domain error that FastMCP masked is raised with its sentence."""
        try:
            return await call_next(context)
        except ArgumentsError as error:
            cause = error.__cause__
            if isinstance(cause, ValidationError):
                fields: list[str] | None = None
                if context.fastmcp_context is not None and any(
                    issue["type"] == "unexpected_keyword_argument"
                    for issue in cause.errors(include_input=False)
                ):
                    tool = await context.fastmcp_context.fastmcp.get_tool(context.message.name)
                    if tool is not None:
                        fields = list(tool.parameters.get("properties", {}))
                raise ToolError(arguments_sentence(cause, fields)) from cause
            raise
        except ToolError as error:
            cause = error.__cause__
            if isinstance(cause, CodeFactoryError):
                raise ToolError(str(cause)) from cause
            raise

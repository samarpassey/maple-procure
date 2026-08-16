"""One JSON line per tool call, and an OpenTelemetry span around it.

MCP's Logging feature is deprecated as of `2026-07-28`; the named migration is stderr and
OpenTelemetry (`docs/SPEC-NOTES.md` §4). So nothing here sends `notifications/message`.

**stdout belongs to the protocol.** On stdio a stray `print` corrupts the JSON-RPC stream, so
this logger writes to stderr and does not propagate to the root logger, whose handlers are
whatever uvicorn or a test runner happened to install.

The span work is entirely the SDK's `OpenTelemetryMiddleware`, which is installed by default on
every `MCPServer` and already reads `traceparent` from `_meta` per the new convention. It is a
no-op until an exporter is configured. This module adds the log line and correlates the two
with the trace id.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import UTC, datetime
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerMiddleware, ServerRequestContext
from mcp.shared.exceptions import MCPError
from opentelemetry.trace import get_current_span

from . import scopes

LOGGER_NAME = "maple_procure.telemetry"

#: Arguments whose values may be logged: closed sets and numbers, nothing a person typed.
#:
#: The default is redaction, which is what matters. Free text reaches these tools as `keywords`,
#: `supplier`, `region` and `reference_number`, and tender descriptions are known to carry
#: inline emails and phone numbers (`KNOWN_LIMITATIONS.md`) — so a search term is exactly the
#: kind of thing that turns an application log into a PII store. A new argument is redacted
#: until someone deliberately adds it here, and `tests/test_observability.py` asserts nothing
#: free-text ever is.
LOGGABLE_ARGUMENTS = frozenset(
    {
        "limit",
        "top_n",
        "group_by",
        "currency",
        "include_contact",
        "since",
        "until",
        "closing_before",
        "category",
        # export_report. `format` is one of two words. `confirm_handle` is deliberately absent:
        # it is a sealed capability token, and `str(N)` still shows whether one was presented,
        # which is the part worth auditing. `tender_refs` is a list and logs as its type.
        "format",
    }
)


def configure(stream: Any = None) -> logging.Logger:
    """Attach a stderr handler that emits the record message verbatim.

    Idempotent: calling it twice does not double every line. The formatter is bare because the
    message is already a complete JSON object — a prefix would make it unparseable.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    target = sys.stderr if stream is None else stream
    for existing in logger.handlers:
        if getattr(existing, "stream", None) is target:
            return logger
    handler = logging.StreamHandler(target)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger


def argument_shape(arguments: Any) -> dict[str, Any]:
    """Describe arguments without reproducing what the caller typed.

    Values on the allowlist are logged as-is; everything else becomes a type name, with a
    length for strings so an empty search can be told from a long one. `include_contact` is the
    argument this is most worth having: it is a bool, so it is safe to log, and it is the one a
    reviewer will want to audit.
    """
    if not isinstance(arguments, dict):
        return {}
    shape: dict[str, Any] = {}
    for name, value in sorted(arguments.items()):
        if value is None:
            shape[name] = None
        elif name in LOGGABLE_ARGUMENTS and not isinstance(value, dict | list):
            # Truncated even though the domain is closed: an argument is whatever the caller
            # sent, and a rejected `group_by` is still a string someone chose.
            shape[name] = value[:40] if isinstance(value, str) else value
        elif isinstance(value, str):
            shape[name] = f"str({len(value)})"
        else:
            shape[name] = type(value).__name__
    return shape


def _rows(result: HandlerResult) -> int | None:
    """`row_count` out of a tool result, whether it came back as a model or a dict."""
    structured = getattr(result, "structured_content", None)
    if structured is None and isinstance(result, dict):
        structured = result.get("structuredContent") or result.get("structured_content")
    if isinstance(structured, dict):
        count = structured.get("row_count")
        return count if isinstance(count, int) else None
    return None


def _is_tool_error(result: HandlerResult) -> bool:
    if getattr(result, "is_error", False):
        return True
    return isinstance(result, dict) and result.get("isError") is True


def _trace_id() -> str | None:
    """The enclosing span's trace id, so a log line can be joined to its span.

    `None` when no OpenTelemetry SDK is configured, which is the default — the API alone
    produces non-recording spans with an all-zero, invalid context.
    """
    context = get_current_span().get_span_context()
    return f"{context.trace_id:032x}" if context.is_valid else None


class ToolCallLog(ServerMiddleware[Any]):
    """Emit one JSON object per `tools/call`, whatever the outcome.

    Only tool calls: `tools/list` and discovery are cacheable reference traffic and logging
    them buries the line anyone actually wants. Failures are logged too — an auth refusal that
    leaves no trace is the one you most need afterwards.
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.logger = logger or logging.getLogger(LOGGER_NAME)

    async def __call__(self, ctx: ServerRequestContext[Any, Any], call_next: CallNext):
        if ctx.method != "tools/call":
            return await call_next(ctx)

        params = ctx.params or {}
        record: dict[str, Any] = {
            "event": "tool_call",
            "ts": datetime.now(UTC).isoformat(),
            "tool": params.get("name"),
            "subject": scopes.subject(),
            # `ctx.request` is whatever the transport attached to the message — the HTTP
            # request over streamable HTTP, and nothing at all over stdio.
            "transport": "stdio" if ctx.request is None else "http",
            "arguments": argument_shape(params.get("arguments")),
        }
        if ctx.request_id is not None:
            record["request_id"] = str(ctx.request_id)

        started = time.perf_counter()
        try:
            result = await call_next(ctx)
        except MCPError as error:
            # A coded refusal — a missing scope, a bad argument. Expected, and worth counting.
            self._emit(record, started, outcome="error", error_code=error.error.code)
            raise
        except Exception as error:
            self._emit(record, started, outcome="exception", error_type=type(error).__qualname__)
            raise
        self._emit(
            record,
            started,
            outcome="tool_error" if _is_tool_error(result) else "ok",
            rows=_rows(result),
        )
        return result

    def _emit(self, record: dict[str, Any], started: float, **fields: Any) -> None:
        record["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        record.update({name: value for name, value in fields.items() if value is not None})
        trace = _trace_id()
        if trace is not None:
            record["trace_id"] = trace
        self.logger.info(json.dumps(record, default=str))


def log_auth_event(
    logger: logging.Logger, *, outcome: str, reason: str, subject: str | None = None
) -> None:
    """Record a transport-level refusal, which never reaches the tool middleware.

    An auth boundary whose rejections leave no trace cannot be reviewed after the fact. The
    presented credential is deliberately absent: logging a rejected token would put a guessed
    or mistyped one — quite possibly a valid one sent to the wrong host — into the log.
    """
    logger.info(
        json.dumps(
            {
                "event": "auth",
                "ts": datetime.now(UTC).isoformat(),
                "outcome": outcome,
                "reason": reason,
                "subject": subject or scopes.UNKNOWN_SUBJECT,
            }
        )
    )


def middleware(logger: logging.Logger | None = None) -> list[Any]:
    """The middleware this project adds, outermost first.

    Notably *not* `OpenTelemetryMiddleware`: the SDK installs one by default, ahead of anything
    passed to the constructor, so adding our own produced two nested SERVER spans per message.
    Being the inner middleware is also what makes the log line's `trace_id` work — the SDK's
    span is already current by the time the line is written.
    """
    return [ToolCallLog(logger)]

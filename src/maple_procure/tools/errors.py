"""Turning query-layer exceptions into JSON-RPC errors a client can act on.

The query layer raises plain Python exceptions and knows nothing about MCP. This is the one
place that maps them, so a new tool cannot invent its own error vocabulary.

Codes come from the implementation-defined range `-32000`–`-32019` (spec `2026-07-28`
repartitioned the space; `-32020` and beyond are reserved). Anything unmapped is deliberately
left alone: the SDK reports it as a tool execution failure, which is the honest outcome for a
bug — unlike the errors below, it is not something the caller can fix by changing arguments.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

from mcp.shared.exceptions import MCPError

from ..confirm import ConfirmationError
from ..db import DatabaseMissingError, MissingProvenanceError
from ..scopes import ScopeError

#: The caller's arguments cannot be served as written — retrying unchanged will not help.
INVALID_ARGUMENT = -32001
#: Not scoped for this. Distinct from invalid input on purpose: the arguments were fine.
FORBIDDEN = -32002
#: The server is fine; its data is not there. Nobody has run `make ingest`.
DATA_UNAVAILABLE = -32003
#: A confirmation handle that cannot be honoured — expired, spent, or bound to other content.
#: Separate from INVALID_ARGUMENT because the remedy is specific: preview again.
CONFIRMATION_INVALID = -32004

# `remedy` tells the caller what to do next. The reader is usually a model deciding what to
# say to a user, and "do not retry as-is" prevents a retry loop that cannot succeed.
# First match wins, so subclasses must precede their bases.
_MAPPING: tuple[tuple[type[Exception], int, str], ...] = (
    (ScopeError, FORBIDDEN, "this needs a token carrying the missing scope; do not retry as-is"),
    (
        ConfirmationError,
        CONFIRMATION_INVALID,
        "call export_report again without confirm_handle to preview and get a fresh one",
    ),
    (DatabaseMissingError, DATA_UNAVAILABLE, "run `make ingest` on the server host"),
    (MissingProvenanceError, DATA_UNAVAILABLE, "run `make ingest` on the server host"),
    (ValueError, INVALID_ARGUMENT, "adjust the arguments and call again"),
)


def as_mcp_errors[F: Callable[..., Any]](fn: F) -> F:
    """Wrap a tool handler so query-layer exceptions surface with a stable code.

    `functools.wraps` matters beyond tidiness here: the SDK builds each tool's input schema by
    inspecting the signature, and `__wrapped__` is what keeps it seeing the real one.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except MCPError:
            raise
        except Exception as exc:
            for exc_type, code, remedy in _MAPPING:
                if isinstance(exc, exc_type):
                    raise MCPError(code=code, message=str(exc), data={"remedy": remedy}) from exc
            raise

    return wrapper  # type: ignore[return-value]

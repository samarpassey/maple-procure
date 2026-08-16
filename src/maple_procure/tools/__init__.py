"""Tool registration, in a fixed order.

`tools/list` must be deterministic (spec `2026-07-28`, SEP-2549): clients cache the list, and
a stable order is what lets an LLM prompt cache hit across sessions. The SDK preserves
registration order, so this tuple *is* the wire order — reordering it is a visible change and
the schema snapshot test will say so.

Search tools come before the tools that drill into what they found, which is also the order a
model needs them in. `export_report` is last: it is the only one that writes.
"""

from __future__ import annotations

from pathlib import Path

from mcp.server.mcpserver import MCPServer

from ..confirm import ConfirmationStore
from . import awards, export, tenders
from .deps import OpenConnection

#: The wire order of `tools/list`.
TOOL_ORDER = (
    "search_tenders",
    "get_tender",
    "search_awards",
    "summarize_spend",
    "export_report",
)

#: Where `export_report` writes. Server configuration — no argument can steer a path here.
DEFAULT_EXPORT_DIR = Path("exports")


def register_all(
    server: MCPServer,
    open_connection: OpenConnection,
    *,
    store: ConfirmationStore,
    export_dir: Path = DEFAULT_EXPORT_DIR,
) -> None:
    tenders.register(server, open_connection)
    awards.register(server, open_connection)
    export.register(server, open_connection, store, export_dir)


__all__ = ["DEFAULT_EXPORT_DIR", "TOOL_ORDER", "register_all"]

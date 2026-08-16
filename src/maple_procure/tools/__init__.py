"""Tool registration, in a fixed order.

`tools/list` must be deterministic (spec `2026-07-28`, SEP-2549): clients cache the list, and
a stable order is what lets an LLM prompt cache hit across sessions. The SDK preserves
registration order, so this tuple *is* the wire order — reordering it is a visible change and
the schema snapshot test will say so.

Search tools come before the tools that drill into what they found, which is also the order a
model needs them in.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import awards, tenders
from .deps import OpenConnection

#: The wire order of `tools/list`. `export_report` joins this in component 6.
TOOL_ORDER = ("search_tenders", "get_tender", "search_awards", "summarize_spend")

_REGISTRARS = (tenders.register, awards.register)


def register_all(server: MCPServer, open_connection: OpenConnection) -> None:
    for registrar in _REGISTRARS:
        registrar(server, open_connection)


__all__ = ["TOOL_ORDER", "register_all"]

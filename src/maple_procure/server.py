"""The MCP server: assembly, transport, and nothing else.

Tool behaviour lives in `tools/`. This module builds the server, hands the tools a way to
reach the database, and runs stdio. Component 4 mounts the same object over streamable HTTP,
so keep transport concerns out of here beyond the entry point at the bottom.

Written against spec `2026-07-28` on `mcp==2.0.0` — see `docs/SPEC-NOTES.md` before changing
anything protocol-shaped. `FastMCP` is `MCPServer` now, there are no protocol sessions, and
MCP logging is deprecated in favour of stderr and OpenTelemetry (component 5).
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import anyio
from mcp.server.caching import CacheHint
from mcp.server.mcpserver import MCPServer
from mcp.server.request_state import RequestStateSecurity

from . import confirm, observability, scopes, tools
from .confirm import ConfirmationStore
from .db import DEFAULT_DB, open_db

SERVER_NAME = "maple-procure"

#: The spec revision this server is written against. Asserted in the scaffold tests, reported
#: by the host's `/version`, and the thing to re-verify `docs/SPEC-NOTES.md` against if it moves.
MCP_SPEC_REVISION = "2026-07-28"

INSTRUCTIONS = """\
MapleProcure answers questions about Canadian federal procurement from official CanadaBuys
records: open tender notices (what is out for bid) and award notices (what has been won).

Two habits make answers from this server trustworthy:

1. Cite the `notice_url` on any notice you mention, when the row has one. It is null where the
   reference number does not resolve on the current CanadaBuys site — rare for tenders, but the
   majority of award notices. A null is deliberate, not missing data: cite the reference number
   instead, and never build a URL yourself, because a guessed link will 404.
2. Repeat what the `notes` field says. Every result states its own limits there — how stale
   the snapshot is, how many rows were withheld, how many contracts disclosed no dollar
   amount. Award totals in particular are floors, never complete figures.

The data is a snapshot from the last ingest, not a live feed, and covers federal
procurement only — not provincial, municipal or Crown corporation contracts."""

# Reference data that changes only when this code does, so a client may cache the list and
# share it across users. Twenty-four hours; a redeploy is what invalidates it in practice.
TOOLS_LIST_TTL_MS = 24 * 60 * 60 * 1000

CACHE_HINTS = {
    "tools/list": CacheHint(ttl_ms=TOOLS_LIST_TTL_MS, scope="public"),
    "server/discover": CacheHint(ttl_ms=TOOLS_LIST_TTL_MS, scope="public"),
}


def build_server(
    db_path: Path | str = DEFAULT_DB,
    *,
    store: ConfirmationStore | None = None,
    export_dir: Path | str = tools.DEFAULT_EXPORT_DIR,
) -> MCPServer:
    """Construct the server with its tools registered in a fixed order.

    `db_path`, `store` and `export_dir` are parameters so a test can point the whole server at
    a fixture database, a fast clock, and a temporary directory. The database file is not
    opened here: a missing one must surface as a tool error the caller can read, not as a crash
    at startup that leaves them with no server to ask.
    """

    def open_connection() -> sqlite3.Connection:
        return open_db(db_path)

    server = MCPServer(
        name=SERVER_NAME,
        title="MapleProcure — Canadian federal procurement",
        instructions=INSTRUCTIONS,
        version=_package_version(),
        cache_hints=CACHE_HINTS,
        # Registered here rather than per transport, so stdio and HTTP are observed alike.
        middleware=observability.middleware(),
        # Governs MRTR `requestState`. Aligned with the confirmation TTL so the two rounds of
        # an elicited export cannot outlive the handle they carry.
        request_state_security=RequestStateSecurity(
            keys=confirm.load_keys(), ttl=confirm.DEFAULT_TTL_SECONDS
        ),
    )
    tools.register_all(
        server,
        open_connection,
        store=store if store is not None else ConfirmationStore(),
        export_dir=Path(export_dir),
    )
    return server


def _package_version() -> str:
    from . import __version__

    return __version__


def main() -> None:
    """Entry point for `make serve-stdio`.

    Scopes are validated here rather than on first use so a typo in `MAPLE_PROCURE_SCOPES`
    fails at startup, where whoever set it is still watching, instead of as a permission error
    hours later. stdout belongs to the protocol — diagnostics go to stderr.
    """
    try:
        granted = scopes.from_environment()
    except ValueError as exc:
        sys.exit(f"{SERVER_NAME}: {exc}")

    observability.configure()
    print(
        f"{SERVER_NAME} on stdio — scopes: {', '.join(sorted(granted))}; db: {DEFAULT_DB}",
        file=sys.stderr,
    )
    # Resolved once and held for the process, rather than re-read from the environment on every
    # check: stdio has exactly one caller, and it gives the log lines a subject to attribute to.
    with scopes.granted(granted, subject=scopes.STDIO_SUBJECT):
        anyio.run(build_server().run_stdio_async)


if __name__ == "__main__":
    main()

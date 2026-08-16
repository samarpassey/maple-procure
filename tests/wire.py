"""Building streamable-HTTP requests by hand.

Not a conftest: `tests/` is not a package, so fixtures come from `conftest.py` and importable
helpers have to live in a plain module on the test path.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from mcp_types._types import (
    CLIENT_CAPABILITIES_META_KEY,
    CLIENT_INFO_META_KEY,
    PROTOCOL_VERSION_META_KEY,
)

from maple_procure.server import MCP_SPEC_REVISION


def rpc(method: str, request_id: int = 1, **params) -> dict:
    """A JSON-RPC request body with the `_meta` envelope the 2026-07-28 wire requires.

    All three namespaced keys are mandatory. Omit the version one and the request is routed as
    legacy, where `server/discover` reports `-32601 Method not found` — which reads like a
    missing handler rather than a malformed envelope.
    """
    envelope = {
        PROTOCOL_VERSION_META_KEY: MCP_SPEC_REVISION,
        CLIENT_INFO_META_KEY: {"name": "tests", "version": "0"},
        CLIENT_CAPABILITIES_META_KEY: {},
    }
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": {"_meta": envelope, **params},
    }


def rpc_headers(
    token: str | None = None, *, method: str = "tools/list", name: str | None = None
) -> dict[str, str]:
    """Headers for a streamable-HTTP POST.

    `Mcp-Method` and `Mcp-Name` are required by the spec, and the server rejects a `tools/call`
    whose `Mcp-Name` disagrees with the tool named in the body.
    """
    headers = {
        "content-type": "application/json",
        "accept": "application/json, text/event-stream",
        "mcp-protocol-version": MCP_SPEC_REVISION,
        "Mcp-Method": method,
    }
    if name is not None:
        headers["Mcp-Name"] = name
    if token is not None:
        headers["authorization"] = f"Bearer {token}"
    return headers


@asynccontextmanager
async def http_client(app) -> AsyncIterator[httpx.AsyncClient]:
    """Drive an ASGI app in-process, with its lifespan run.

    The lifespan matters: the streamable-HTTP session manager starts its task group there, and
    without it every POST to `/mcp` fails with "Task group is not initialized".
    """
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client

"""Scaffold checks — the environment is what the docs claim it is.

These exist so component 0 is verifiable and so a version drift in the MCP SDK fails here
rather than three components later.
"""

from importlib.metadata import version


def test_package_imports():
    import maple_procure

    assert maple_procure.__version__ == "0.1.0"


def test_mcp_sdk_is_pinned_to_2_0_0():
    # docs/SPEC-NOTES.md is written against this exact version. If it changes,
    # re-verify the import map in that file before changing this assertion.
    assert version("mcp") == "2.0.0"


def test_mcp_server_api_is_where_spec_notes_says_it_is():
    from mcp.server.mcpserver import MCPServer

    for attr in ("tool", "run_stdio_async", "streamable_http_app", "middleware"):
        assert hasattr(MCPServer, attr), f"MCPServer.{attr} missing"


def test_features_the_build_plan_depends_on_exist():
    from mcp.server._otel import OpenTelemetryMiddleware, extract_trace_context  # noqa: F401
    from mcp.server.auth.provider import TokenVerifier  # noqa: F401
    from mcp.server.request_state import AESGCMRequestStateCodec  # noqa: F401

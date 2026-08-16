"""The auth boundary, over real HTTP requests through the whole stack.

The rule this file exists for (`.claude/rules/tests.md` §2): no token, bad token, and each
scope, with 401 and 403 kept distinct. Everything here goes through the ASGI app, so it
exercises the middleware, the mount, the streamable-HTTP transport and the tool handlers
together — the places where an auth check gets bypassed are the seams between them.
"""

from __future__ import annotations

import json

import pytest
from wire import http_client, rpc, rpc_headers

from maple_procure import auth, scopes
from maple_procure.app import BASELINE_SCOPE, create_app
from maple_procure.auth import TokenConfigError
from maple_procure.server import MCP_SPEC_REVISION
from maple_procure.tools import errors

REFERENCE = "cb-51-20733894"


def structured(response) -> dict:
    """The tool payload out of a JSON-RPC success."""
    return json.loads(response.json()["result"]["content"][0]["text"])


async def call_tool(client, token, name, **arguments):
    return await client.post(
        "/mcp",
        json=rpc("tools/call", name=name, arguments=arguments),
        headers=rpc_headers(token, method="tools/call", name=name),
    )


# --- the endpoints that must not require a credential -------------------------------------


async def test_healthz_is_reachable_without_a_token(http):
    # A platform health check has no credential. One that 401s marks the deploy permanently
    # unhealthy, and nothing else about the service ever gets a chance to work.
    async with http() as client:
        response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_healthz_does_not_touch_the_database(tmp_path):
    # The deploy target rebuilds the database at boot; a health check that opened it would fail
    # every cold start. Pointed at a path that does not exist, health must still be ok.
    app = create_app(tmp_path / "absent.sqlite", tokens=(), host="testserver")
    async with http_client(app) as client:
        response = await client.get("/healthz")
    assert response.status_code == 200


async def test_version_reports_the_spec_revision(http):
    async with http() as client:
        body = (await client.get("/version")).json()
    assert body["mcp_spec_revision"] == MCP_SPEC_REVISION
    assert body["transport"] == "streamable-http"


async def test_version_leaks_no_configuration(http):
    async with http() as client:
        body = (await client.get("/version")).text
    assert "sec-" not in body and auth.TOKENS_ENV not in body


# --- 401: we do not know who you are ------------------------------------------------------


async def test_no_token_is_rejected(http):
    async with http() as client:
        response = await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers())
    assert response.status_code == 401


async def test_a_bad_token_is_rejected(http):
    async with http() as client:
        response = await client.post(
            "/mcp", json=rpc("tools/list"), headers=rpc_headers("not-a-real-token")
        )
    assert response.status_code == 401


async def test_the_two_401s_are_distinguishable(http):
    async with http() as client:
        missing = await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers())
        wrong = await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers("nope"))
    assert missing.json()["error"] == auth.INVALID_REQUEST
    assert wrong.json()["error"] == auth.INVALID_TOKEN


async def test_a_rejection_carries_a_challenge_header(http):
    async with http() as client:
        response = await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers())
    assert response.headers["www-authenticate"].startswith("Bearer ")


async def test_an_unauthenticated_request_never_reaches_the_tools(http):
    # The refusal must be the transport's, not a tool result that happens to be empty.
    async with http() as client:
        response = await call_tool(client, None, "search_tenders", limit=1)
    assert response.status_code == 401
    assert "result" not in response.json()


# --- 403: we know who you are, and no ------------------------------------------------------


async def test_a_token_without_the_baseline_scope_is_forbidden(http):
    # `scopeless` holds `export` but not `read`, so it cannot use the endpoint at all.
    async with http() as client:
        response = await client.post(
            "/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-scopeless")
        )
    assert response.status_code == 403
    assert response.json()["error"] == auth.INSUFFICIENT_SCOPE


async def test_401_and_403_are_not_the_same_answer(http):
    # The distinction the rules call for: one says re-authenticate, the other says do not
    # bother. Collapsing them would send a client into a pointless retry loop.
    async with http() as client:
        unauthenticated = await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers())
        unauthorized = await client.post(
            "/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-scopeless")
        )
    assert (unauthenticated.status_code, unauthorized.status_code) == (401, 403)


async def test_the_baseline_scope_is_read(http):
    assert BASELINE_SCOPE == scopes.READ


# --- a valid token gets through -------------------------------------------------------------


async def test_a_read_token_can_list_tools(http):
    async with http() as client:
        response = await client.post(
            "/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-basic")
        )
    assert response.status_code == 200
    assert [tool["name"] for tool in response.json()["result"]["tools"]]


async def test_a_read_token_can_call_a_tool_and_gets_provenance(http):
    async with http() as client:
        response = await call_tool(client, "sec-basic", "search_tenders", limit=1)
    payload = structured(response)
    assert payload["row_count"] == 1
    assert payload["as_of"] and payload["source_file"]


async def test_the_mcp_endpoint_answers_at_exactly_slash_mcp(http):
    # A 307 to /mcp/ would break clients that will not replay a POST body on a redirect.
    async with http() as client:
        response = await client.post(
            "/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-basic")
        )
    assert response.status_code == 200


# --- the pii scope, end to end ---------------------------------------------------------------


async def test_a_read_token_cannot_read_contacts(http):
    async with http() as client:
        response = await call_tool(
            client, "sec-basic", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    # Authenticated, so this is a JSON-RPC refusal inside a 200 — the model can read it and
    # explain it, which a bare transport 403 would not let it do.
    assert response.status_code == 200
    assert response.json()["error"]["code"] == errors.FORBIDDEN


async def test_a_read_token_gets_no_contact_data_in_the_refusal(http):
    async with http() as client:
        response = await call_tool(
            client, "sec-basic", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    assert "@" not in response.text


async def test_a_pii_token_can_read_contacts(http):
    async with http() as client:
        response = await call_tool(
            client, "sec-analyst", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    contact = structured(response)["rows"][0]["contact"]
    assert set(contact) == {"contact_name", "contact_email", "contact_phone"}


async def test_a_pii_token_still_withholds_contacts_by_default(http):
    async with http() as client:
        response = await call_tool(client, "sec-analyst", "get_tender", reference_number=REFERENCE)
    assert "contact" not in structured(response)["rows"][0]


async def test_scopes_do_not_leak_between_requests(http):
    # The scopes contextvar is per-request. If it leaked, a pii call followed by a basic call
    # would hand the basic caller contacts — so run them in that order on one connection.
    async with http() as client:
        await call_tool(
            client, "sec-analyst", "get_tender", reference_number=REFERENCE, include_contact=True
        )
        response = await call_tool(
            client, "sec-basic", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    assert response.json()["error"]["code"] == errors.FORBIDDEN


async def test_a_token_holding_export_still_cannot_read_contacts(http):
    # Scopes are not a ladder: `export` is not a superset of `pii`.
    async with http() as client:
        response = await call_tool(
            client, "sec-writer", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    assert response.json()["error"]["code"] == errors.FORBIDDEN


# --- configuration safety ----------------------------------------------------------------


def test_building_the_app_without_tokens_configured_fails_loudly(monkeypatch, fixture_db_path):
    # Serving an endpoint no one can authenticate to is a misconfiguration, not a mode.
    monkeypatch.delenv(auth.TOKENS_ENV, raising=False)
    with pytest.raises(TokenConfigError, match=auth.TOKENS_ENV):
        create_app(fixture_db_path)


def test_tokens_can_be_supplied_by_the_environment(monkeypatch, fixture_db_path):
    monkeypatch.setenv(auth.TOKENS_ENV, "ci:sec-ci:read")
    create_app(fixture_db_path, host="testserver")  # does not raise

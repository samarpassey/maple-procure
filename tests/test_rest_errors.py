"""Every way a REST request can fail, and the status each one gets.

The consumer is a workflow engine: it polls, branches on what comes back, and cannot ask a
follow-up question. So the line these tests keep drawing is the one an automated caller acts
on — a 4xx will fail identically forever, a 5xx is worth retrying. A validation bug that
answered 500 would have a pipeline retry a malformed request three times and log it as
transient, which is the failure this file exists to prevent.
"""

from __future__ import annotations

import pytest
from conftest import HTTP_TOKENS
from wire import http_client, rpc, rpc_headers

from maple_procure.app import create_app

REFERENCE = "cb-51-20733894"
SEARCH = "/v1/tenders/search"

#: `basic` holds `read` alone — the shape of token the pipeline will actually use.
PIPELINE = {"authorization": "Bearer sec-basic"}
#: `analyst` additionally holds `pii`.
ANALYST = {"authorization": "Bearer sec-analyst"}
#: `scopeless` holds `export` but not `read`, so it cannot reach the routes at all.
SCOPELESS = {"authorization": "Bearer sec-scopeless"}


def tender(reference: str = REFERENCE) -> str:
    return f"/v1/tenders/{reference}"


# --- 401 and 403 stay apart, as they do at /mcp ---------------------------------------------


async def test_a_missing_header_and_an_unknown_token_are_both_401_but_distinguishable(http):
    async with http() as client:
        missing = await client.get(SEARCH)
        unknown = await client.get(SEARCH, headers={"authorization": "Bearer not-a-real-token"})
    assert (missing.status_code, unknown.status_code) == (401, 401)
    assert missing.json()["error"] == "invalid_request"
    assert unknown.json()["error"] == "invalid_token"


async def test_the_rest_and_mcp_refusals_match_for_the_same_credential(http):
    # One boundary, two doors. Both go through `auth.resolve`, and this is what says so.
    async with http() as client:
        for headers, token in ((None, None), ({"authorization": "Bearer nope"}, "nope")):
            rest = await client.get(SEARCH, headers=headers or {})
            mcp = await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers(token))
            assert rest.status_code == mcp.status_code
            assert rest.json()["error"] == mcp.json()["error"]


async def test_a_token_without_the_read_scope_is_403(http):
    async with http() as client:
        response = await client.get(SEARCH, headers=SCOPELESS)
    assert response.status_code == 403
    assert response.json()["error"] == "insufficient_scope"


async def test_a_refusal_carries_the_challenge_header(http):
    async with http() as client:
        response = await client.get(SEARCH)
    assert response.headers["www-authenticate"].startswith("Bearer ")


async def test_no_credential_never_reaches_the_data(http):
    async with http() as client:
        response = await client.get(SEARCH)
    assert "rows" not in response.json()


# --- the pii gate, as a status ---------------------------------------------------------------


async def test_include_contact_without_pii_is_403(http):
    # The token n8n will hold. The refusal has to be the status, not a 200 carrying an error.
    async with http() as client:
        response = await client.get(tender(), params={"include_contact": "true"}, headers=PIPELINE)
    assert response.status_code == 403
    assert response.json()["error"] == "insufficient_scope"


async def test_a_pii_refusal_returns_no_rows_at_all(http):
    async with http() as client:
        response = await client.get(tender(), params={"include_contact": "true"}, headers=PIPELINE)
    assert "rows" not in response.json()


async def test_contacts_are_withheld_by_default_even_for_a_pii_token(http):
    async with http() as client:
        response = await client.get(tender(), headers=ANALYST)
    assert "contact" not in response.json()["rows"][0]


async def test_a_pii_token_asking_explicitly_gets_the_contact(http):
    async with http() as client:
        response = await client.get(tender(), params={"include_contact": "true"}, headers=ANALYST)
    assert response.status_code == 200
    assert "contact" in response.json()["rows"][0]


# --- 422: the caller's arguments, not the server's fault ---------------------------------------


@pytest.mark.parametrize("limit", [101, 500, 0, -1])
async def test_a_limit_outside_the_range_is_rejected_not_clamped(http, limit):
    # Clamping would answer 200 with fewer rows than asked for and no way to tell. The MCP
    # schema declares maximum 100 and rejects too, so this is parity, not a new rule.
    async with http() as client:
        response = await client.get(SEARCH, params={"limit": limit}, headers=PIPELINE)
    assert response.status_code == 422


@pytest.mark.parametrize("given", ["banana", "2026-13-45", "2026-02-30", "01-09-2026"])
async def test_a_malformed_closing_before_is_422_not_500(http, given):
    # The operational one: n8n retries 5xx and not 4xx. A validation bug answering 500 makes
    # every malformed request retry three times and look transient.
    async with http() as client:
        response = await client.get(SEARCH, params={"closing_before": given}, headers=PIPELINE)
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_argument"


async def test_unsearchable_keywords_are_422_not_500(http):
    async with http() as client:
        response = await client.get(SEARCH, params={"keywords": "!!!"}, headers=PIPELINE)
    assert response.status_code == 422


async def test_every_422_shares_one_body_shape(http):
    # Signature validation and query-layer validation are the same failure to a caller, so
    # reading the reason must not need a branch.
    async with http() as client:
        from_signature = await client.get(SEARCH, params={"limit": 500}, headers=PIPELINE)
        from_query = await client.get(SEARCH, params={"closing_before": "banana"}, headers=PIPELINE)
    for response in (from_signature, from_query):
        assert response.json()["error"] == "invalid_argument"
        assert response.json()["error_description"]


async def test_region_is_refused_rather_than_silently_ignored(http):
    # Ignoring it would rebuild the retrieval hole one level up: a caller porting from the MCP
    # surface would pass it, get unfiltered results, and have no way to tell the filter never
    # ran. See `rest.search_tenders` for why the filter itself is not offered.
    async with http() as client:
        response = await client.get(SEARCH, params={"region": "Ontario"}, headers=PIPELINE)
    assert response.status_code == 422
    assert "regions_of_delivery" in response.json()["error_description"]


# --- 503: the one failure worth retrying --------------------------------------------------------


async def test_a_missing_database_is_503_not_500(tmp_path):
    # The process is fine and the data is not, which on this deploy is a cold start
    # re-ingesting. A caller that backs off will succeed, and 503 is what tells it to.
    app = create_app(tmp_path / "absent.sqlite", tokens=HTTP_TOKENS, host="testserver")
    async with http_client(app) as client:
        response = await client.get(SEARCH, headers=PIPELINE)
    assert response.status_code == 503
    assert response.json()["error"] == "data_unavailable"
    assert "make ingest" in response.json()["error_description"]


async def test_a_missing_database_is_not_confused_with_a_bad_request(tmp_path):
    app = create_app(tmp_path / "absent.sqlite", tokens=HTTP_TOKENS, host="testserver")
    async with http_client(app) as client:
        unauthenticated = await client.get(SEARCH)
    # Auth is still decided before the data is touched, so a missing database cannot mask a
    # credential problem or the other way round.
    assert unauthenticated.status_code == 401

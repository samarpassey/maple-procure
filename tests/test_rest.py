"""The REST surface: what it returns when it works, and its parity with the MCP tools.

Someone who knows one surface should find no surprises in the other, so several of these
assert the two agree rather than asserting a literal. The status map — every way a request can
fail, and which of those a workflow engine should retry — is `test_rest_errors.py`.
"""

from __future__ import annotations

import json

from wire import rpc, rpc_headers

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


# --- the happy paths -----------------------------------------------------------------------


async def test_search_returns_rows_with_provenance(http):
    async with http() as client:
        response = await client.get(SEARCH, params={"limit": 3}, headers=PIPELINE)
    assert response.status_code == 200
    payload = response.json()
    assert payload["row_count"] == 3
    assert payload["as_of"] and payload["source_file"]


async def test_a_known_reference_returns_one_full_record(http):
    async with http() as client:
        response = await client.get(tender(), headers=PIPELINE)
    assert response.status_code == 200
    assert response.json()["rows"][0]["reference_number"] == REFERENCE


async def test_keyword_and_category_filters_work(http):
    async with http() as client:
        response = await client.get(
            SEARCH, params={"keywords": "physician", "category": "Services"}, headers=PIPELINE
        )
    assert response.status_code == 200
    assert response.json()["total_matches"] >= 1


# --- the envelope is the same one the tools return ------------------------------------------


async def test_every_response_carries_the_full_envelope(http):
    # Not a slimmer shape for the automated caller. The caveats matter more here, not less:
    # nothing downstream is reading prose and adjusting, so a triage decision has to be
    # explainable from the payload alone.
    async with http() as client:
        response = await client.get(SEARCH, params={"limit": 1}, headers=PIPELINE)
    payload = response.json()
    for key in (
        "rows",
        "row_count",
        "total_matches",
        "withheld",
        "truncated",
        "as_of",
        "source_file",
        "source_last_modified",
        "source_row_count",
        "coverage",
        "notes",
    ):
        assert key in payload, f"{key} missing from the REST envelope"


async def test_rest_and_mcp_return_the_same_payload_for_the_same_query(http):
    # The strongest statement of parity available: one behaviour, described once.
    async with http() as client:
        rest = await client.get(SEARCH, params={"limit": 5}, headers=PIPELINE)
        mcp = await client.post(
            "/mcp",
            json=rpc("tools/call", name="search_tenders", arguments={"limit": 5}),
            headers=rpc_headers("sec-basic", method="tools/call", name="search_tenders"),
        )
    from_tool = json.loads(mcp.json()["result"]["content"][0]["text"])
    assert rest.json() == from_tool


async def test_truncation_is_stated_rather_than_silent(http):
    async with http() as client:
        response = await client.get(SEARCH, params={"limit": 1}, headers=PIPELINE)
    payload = response.json()
    assert payload["truncated"] is True
    assert payload["withheld"] == payload["total_matches"] - 1
    assert any("withheld" in note for note in payload["notes"])


# --- empty is not an error ------------------------------------------------------------------


async def test_keywords_matching_nothing_are_200_and_empty_not_404(http):
    # A pipeline branches on status first. "Nothing matched today" is a successful poll, and
    # a 404 would put it down the error path on the most ordinary outcome there is.
    async with http() as client:
        response = await client.get(SEARCH, params={"keywords": "zzzznotathing"}, headers=PIPELINE)
    assert response.status_code == 200
    assert response.json()["rows"] == []
    assert response.json()["row_count"] == 0


async def test_an_unknown_reference_is_200_and_empty_not_404(http):
    # Matches the MCP tool, whose description promises an unknown reference "returns no rows
    # rather than an error".
    async with http() as client:
        response = await client.get(tender("NO-SUCH-REFERENCE"), headers=PIPELINE)
    assert response.status_code == 200
    assert response.json()["rows"] == []


async def test_an_unknown_reference_still_carries_provenance(http):
    # So a caller can tell "this snapshot does not contain it" from "the lookup never ran".
    async with http() as client:
        response = await client.get(tender("NO-SUCH-REFERENCE"), headers=PIPELINE)
    assert response.json()["as_of"]


async def test_the_two_surfaces_agree_that_an_unknown_reference_is_not_an_error(http):
    async with http() as client:
        rest = await client.get(tender("NO-SUCH-REFERENCE"), headers=PIPELINE)
        mcp = await client.post(
            "/mcp",
            json=rpc(
                "tools/call",
                name="get_tender",
                arguments={"reference_number": "NO-SUCH-REFERENCE"},
            ),
            headers=rpc_headers("sec-basic", method="tools/call", name="get_tender"),
        )
    assert rest.json() == json.loads(mcp.json()["result"]["content"][0]["text"])

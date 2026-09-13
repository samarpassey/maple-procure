"""Tool behaviour, exercised through `call_tool` — the path a client actually takes.

What the tool layer adds on top of the tested query layer is exactly three things, so that is
what these test: the PII gate, the coverage wording, and the error codes.
"""

from __future__ import annotations

import pytest
from mcp.shared.exceptions import MCPError

from maple_procure import scopes
from maple_procure.server import build_server
from maple_procure.tools import errors

REFERENCE = "cb-51-20733894"  # a real reference in tests/fixtures/sample_tenders.csv


async def call(server, name, **arguments):
    return (await server.call_tool(name, arguments)).structured_content


# --- the PII gate -----------------------------------------------------------------------


async def test_contacts_are_absent_by_default(mcp_server, read_only_scopes):
    payload = await call(mcp_server, "get_tender", reference_number=REFERENCE)
    assert "contact" not in payload["rows"][0]


async def test_asking_for_contacts_without_the_pii_scope_is_refused(mcp_server, read_only_scopes):
    with pytest.raises(MCPError) as raised:
        await call(mcp_server, "get_tender", reference_number=REFERENCE, include_contact=True)
    assert raised.value.code == errors.FORBIDDEN


async def test_a_refused_pii_request_returns_no_rows_at_all(mcp_server, read_only_scopes):
    # The check runs before the query, so there is no result object holding contacts that a
    # later change could accidentally start serialising.
    with pytest.raises(MCPError) as raised:
        await call(mcp_server, "get_tender", reference_number=REFERENCE, include_contact=True)
    assert "contact" not in str(raised.value.data)


async def test_the_pii_scope_unlocks_contacts(mcp_server):
    with scopes.granted({scopes.READ, scopes.PII}):
        payload = await call(
            mcp_server, "get_tender", reference_number=REFERENCE, include_contact=True
        )
    assert set(payload["rows"][0]["contact"]) == {"contact_name", "contact_email", "contact_phone"}


async def test_the_pii_scope_alone_does_not_leak_contacts(mcp_server):
    # Holding `pii` is necessary, not sufficient — the caller must still ask.
    with scopes.granted({scopes.READ, scopes.PII}):
        payload = await call(mcp_server, "get_tender", reference_number=REFERENCE)
    assert "contact" not in payload["rows"][0]


async def test_search_results_never_carry_contact_fields(mcp_server):
    with scopes.granted({scopes.READ, scopes.PII}):
        payload = await call(mcp_server, "search_tenders", limit=50)
    leaked = {key for row in payload["rows"] for key in row if key.startswith("contact")}
    assert leaked == set()


# --- provenance and coverage wording ----------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_tenders", {}),
        ("get_tender", {"reference_number": REFERENCE}),
        ("search_awards", {}),
        ("summarize_spend", {}),
    ],
)
async def test_every_tool_carries_provenance(mcp_server, read_only_scopes, tool, arguments):
    payload = await call(mcp_server, tool, **arguments)
    assert payload["as_of"] and payload["source_file"]
    assert payload["row_count"] == len(payload["rows"])


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_tenders", {}),
        ("get_tender", {"reference_number": REFERENCE}),
        ("search_awards", {}),
        ("summarize_spend", {}),
    ],
)
async def test_every_result_states_its_own_freshness(mcp_server, read_only_scopes, tool, arguments):
    payload = await call(mcp_server, tool, **arguments)
    assert "snapshot, not a live feed" in payload["notes"][0]


async def test_truncation_is_stated_not_silent(mcp_server, read_only_scopes):
    payload = await call(mcp_server, "search_tenders", limit=2)
    assert payload["truncated"] and payload["withheld"] == payload["total_matches"] - 2
    assert any("withheld" in note for note in payload["notes"])


async def test_the_truncation_note_names_an_argument_the_tool_actually_has(
    mcp_server, read_only_scopes
):
    # summarize_spend caps its ranking with top_n; telling a model to raise `limit` would send
    # it to an argument that does not exist.
    payload = await call(mcp_server, "summarize_spend", top_n=1)
    note = next(note for note in payload["notes"] if "withheld" in note)
    assert "`top_n`" in note and "`limit`" not in note


async def test_a_region_search_reports_the_notices_it_could_not_consider(
    mcp_server, read_only_scopes
):
    payload = await call(mcp_server, "search_tenders", region="Ontario")
    excluded = payload["coverage"]["region_unspecified_excluded"]
    assert excluded > 0, "fixture no longer has blank-region tenders; this test needs new data"
    assert any(str(excluded) in note and "no region" in note for note in payload["notes"])


async def test_award_searches_state_how_many_rows_hid_their_value(mcp_server, read_only_scopes):
    payload = await call(mcp_server, "search_awards", limit=1)
    unvalued = payload["coverage"]["unvalued_rows"]
    assert unvalued > 0, "fixture no longer has undisclosed award values; this test needs new data"
    assert any("disclose no dollar value" in note for note in payload["notes"])


async def test_spend_totals_are_described_as_a_floor(mcp_server, read_only_scopes):
    payload = await call(mcp_server, "summarize_spend", group_by="supplier")
    assert any("floor, not a complete figure" in note for note in payload["notes"])


async def test_spend_totals_name_the_currencies_they_left_out(mcp_server, read_only_scopes):
    payload = await call(mcp_server, "summarize_spend", currency="CAD")
    others = set(payload["coverage"]["rows_by_currency"]) - {"CAD"}
    assert others, "fixture is single-currency; this test needs new data"
    note = next(note for note in payload["notes"] if "not included above" in note)
    assert all(name in note for name in others)


async def test_a_single_currency_period_omits_the_other_currency_note(mcp_server, read_only_scopes):
    payload = await call(mcp_server, "summarize_spend", currency="USD", since="2099-01-01")
    assert not any("not included above" in note for note in payload["notes"])


async def test_an_unknown_reference_number_is_an_empty_result_not_an_error(
    mcp_server, read_only_scopes
):
    payload = await call(mcp_server, "get_tender", reference_number="NOT-A-REFERENCE")
    assert payload["rows"] == [] and payload["as_of"]
    assert any("No such reference number" in note for note in payload["notes"])


# --- error codes ------------------------------------------------------------------------


async def test_unsearchable_keywords_map_to_invalid_argument(mcp_server, read_only_scopes):
    with pytest.raises(MCPError) as raised:
        await call(mcp_server, "search_tenders", keywords="!!!")
    assert raised.value.code == errors.INVALID_ARGUMENT


async def test_a_bad_group_by_maps_to_invalid_argument(mcp_server, read_only_scopes):
    with pytest.raises(MCPError) as raised:
        await call(mcp_server, "summarize_spend", group_by="wombat")
    assert raised.value.code == errors.INVALID_ARGUMENT
    assert "buyer" in raised.value.message, "the message should name the valid choices"


async def test_a_malformed_date_maps_to_invalid_argument(mcp_server, read_only_scopes):
    # Previously this returned a full result: dates compare as text, so `<= 'banana'` matched
    # every row. A wrong answer carrying provenance is worse than an error the caller can fix.
    with pytest.raises(MCPError) as raised:
        await call(mcp_server, "search_tenders", closing_before="banana")
    assert raised.value.code == errors.INVALID_ARGUMENT
    assert "closing_before" in raised.value.message, "the message should name the argument"


async def test_an_impossible_date_maps_to_invalid_argument(mcp_server, read_only_scopes):
    with pytest.raises(MCPError) as raised:
        await call(mcp_server, "search_awards", since="2026-02-30")
    assert raised.value.code == errors.INVALID_ARGUMENT


async def test_a_missing_database_maps_to_data_unavailable(tmp_path, read_only_scopes):
    server = build_server(tmp_path / "absent.sqlite")
    with pytest.raises(MCPError) as raised:
        await call(server, "search_tenders")
    assert raised.value.code == errors.DATA_UNAVAILABLE
    assert "make ingest" in raised.value.data["remedy"]


async def test_error_codes_stay_inside_the_implementation_defined_range():
    # -32020 and beyond is reserved for the spec (2026-07-28 repartitioned the space).
    for code in (errors.INVALID_ARGUMENT, errors.FORBIDDEN, errors.DATA_UNAVAILABLE):
        assert -32019 <= code <= -32000


async def test_forbidden_and_invalid_argument_are_distinguishable(mcp_server, read_only_scopes):
    # A caller must be able to tell "fix your arguments" from "you will never be allowed".
    assert errors.FORBIDDEN != errors.INVALID_ARGUMENT

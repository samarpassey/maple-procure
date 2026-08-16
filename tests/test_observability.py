"""The tool-call log line, and the guarantee that it never contains what a caller typed.

The redaction tests are the point of this file. A log is the easiest place for personal data to
accumulate unnoticed: it is written by default, kept longer than anything else, and read by
more people. Tender descriptions in this dataset carry inline emails and phone numbers
(`KNOWN_LIMITATIONS.md`), so a search term is exactly the wrong thing to record.
"""

from __future__ import annotations

import io
import json
import logging

import pytest
from wire import rpc, rpc_headers

from maple_procure import observability, scopes
from maple_procure.tools import errors

REFERENCE = "cb-51-20733894"
EMAIL = "procurement.officer@example.invalid"


async def call(client, token, name, **arguments):
    return await client.post(
        "/mcp",
        json=rpc("tools/call", name=name, arguments=arguments),
        headers=rpc_headers(token, method="tools/call", name=name),
    )


def records(buffer, event=None):
    parsed = [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip()]
    return [r for r in parsed if event is None or r.get("event") == event]


# --- redaction --------------------------------------------------------------------------


def test_free_text_arguments_are_reduced_to_a_shape():
    shape = observability.argument_shape({"keywords": f"snow removal {EMAIL}"})
    assert shape["keywords"] == f"str({len(f'snow removal {EMAIL}')})"


def test_a_redacted_argument_leaks_no_substring_of_its_value():
    shape = observability.argument_shape({"supplier": "Kwakiutl Contracting Ltd"})
    assert "Kwakiutl" not in json.dumps(shape)


@pytest.mark.parametrize("name", ["keywords", "supplier", "region", "reference_number"])
def test_no_free_text_argument_is_ever_on_the_allowlist(name):
    # The guard that matters when someone adds a tool: these carry whatever a user typed.
    assert name not in observability.LOGGABLE_ARGUMENTS


def test_closed_set_arguments_are_logged_in_full():
    shape = observability.argument_shape({"group_by": "supplier", "limit": 20})
    assert shape == {"group_by": "supplier", "limit": 20}


def test_include_contact_is_logged_because_it_is_the_one_worth_auditing():
    shape = observability.argument_shape({"include_contact": True})
    assert shape["include_contact"] is True


def test_an_allowlisted_string_is_still_truncated():
    shape = observability.argument_shape({"group_by": "x" * 200})
    assert len(shape["group_by"]) == 40


def test_none_arguments_survive_as_none():
    assert observability.argument_shape({"region": None}) == {"region": None}


def test_a_non_dict_argument_payload_does_not_explode():
    assert observability.argument_shape("not a dict") == {}


async def test_the_allowlist_has_no_stale_entries(connected):
    # An allowlisted name that no tool accepts is dead config that will mislead the next reader.
    async with connected() as client:
        tools = (await client.list_tools()).tools
    known = {name for tool in tools for name in tool.input_schema.get("properties", {})}
    assert observability.LOGGABLE_ARGUMENTS <= known


async def test_every_tool_argument_is_either_allowlisted_or_redacted(connected):
    # Forces a deliberate decision per argument rather than a default nobody chose.
    async with connected() as client:
        tools = (await client.list_tools()).tools
    for tool in tools:
        for name in tool.input_schema.get("properties", {}):
            shape = observability.argument_shape({name: "a value"})
            allowlisted = name in observability.LOGGABLE_ARGUMENTS
            assert (shape[name] == "a value") is allowlisted, name


# --- the log line -----------------------------------------------------------------------


async def test_a_tool_call_emits_one_line(http, log_stream):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", limit=1)
    assert len(records(log_stream, "tool_call")) == 1


async def test_the_line_carries_what_the_plan_asked_for(http, log_stream):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", limit=1)
    (record,) = records(log_stream, "tool_call")
    assert record["tool"] == "search_tenders"
    assert record["subject"] == "basic"
    assert record["outcome"] == "ok"
    assert record["rows"] == 1
    assert record["request_id"] and record["ts"]
    assert isinstance(record["duration_ms"], float)


async def test_a_search_term_never_reaches_the_log(http, log_stream):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", keywords=f"roofing {EMAIL}", limit=1)
    assert EMAIL not in log_stream.getvalue()
    assert "roofing" not in log_stream.getvalue()


async def test_the_log_records_that_contacts_were_requested(http, log_stream):
    async with http() as client:
        await call(
            client, "sec-analyst", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    (record,) = records(log_stream, "tool_call")
    assert record["arguments"]["include_contact"] is True


async def test_returned_contact_details_do_not_reach_the_log(http, log_stream):
    # The result carries real contact fields; only the shape of the *arguments* is logged, and
    # nothing about the rows beyond how many there were.
    async with http() as client:
        await call(
            client, "sec-analyst", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    assert "@" not in log_stream.getvalue()


async def test_a_refused_call_is_logged_with_its_code(http, log_stream):
    async with http() as client:
        await call(
            client, "sec-basic", "get_tender", reference_number=REFERENCE, include_contact=True
        )
    (record,) = records(log_stream, "tool_call")
    assert record["outcome"] == "error"
    assert record["error_code"] == errors.FORBIDDEN


async def test_a_bad_argument_is_logged_as_an_error(http, log_stream):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", keywords="!!!")
    (record,) = records(log_stream, "tool_call")
    assert record["error_code"] == errors.INVALID_ARGUMENT


async def test_listing_tools_is_not_logged(http, log_stream):
    # Reference traffic is cacheable and high-volume; logging it buries the useful lines.
    async with http() as client:
        await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-basic"))
    assert records(log_stream, "tool_call") == []


async def test_the_subject_distinguishes_callers(http, log_stream):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", limit=1)
        await call(client, "sec-analyst", "search_tenders", limit=1)
    assert [r["subject"] for r in records(log_stream, "tool_call")] == ["basic", "analyst"]


async def test_the_transport_is_recorded(http, log_stream):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", limit=1)
    assert records(log_stream, "tool_call")[0]["transport"] == "http"


async def test_a_non_http_call_is_logged_as_stdio(connected, log_stream):
    # Goes through the real protocol rather than `MCPServer.call_tool`, which bypasses the
    # middleware chain entirely — middleware runs in the request runner, not the direct API.
    with scopes.granted({scopes.READ}, subject=scopes.STDIO_SUBJECT):
        async with connected() as client:
            await client.call_tool("search_tenders", {"limit": 1})
    (record,) = records(log_stream, "tool_call")
    assert record["transport"] == "stdio"
    assert record["subject"] == scopes.STDIO_SUBJECT


# --- auth events ------------------------------------------------------------------------


async def test_an_auth_refusal_is_logged(http, log_stream):
    async with http() as client:
        await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers("wrong-token"))
    (record,) = records(log_stream, "auth")
    assert record["outcome"] == "refused_401"
    assert record["reason"] == "invalid_token"


async def test_a_scope_refusal_is_logged_as_403(http, log_stream):
    async with http() as client:
        await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-scopeless"))
    (record,) = records(log_stream, "auth")
    assert record["outcome"] == "refused_403"


async def test_a_rejected_credential_is_never_logged(http, log_stream):
    # Someone mistyping a host sends a *valid* token to the wrong place; logging rejected
    # credentials would collect real secrets from exactly those accidents.
    async with http() as client:
        await client.post("/mcp", json=rpc("tools/list"), headers=rpc_headers("sec-analyst-typo"))
    assert "sec-analyst" not in log_stream.getvalue()


# --- logger plumbing --------------------------------------------------------------------


def test_configure_is_idempotent():
    logger = logging.getLogger(observability.LOGGER_NAME)
    saved = logger.handlers[:]
    logger.handlers.clear()
    try:
        buffer = io.StringIO()
        observability.configure(buffer)
        observability.configure(buffer)
        logger.info("once")
        assert buffer.getvalue().count("once") == 1
    finally:
        logger.handlers.clear()
        logger.handlers.extend(saved)


def test_the_logger_does_not_propagate_to_the_root():
    # stdout belongs to the JSON-RPC stream on stdio. A root handler writing there would
    # corrupt the protocol, so this logger must never hand records upward.
    assert logging.getLogger(observability.LOGGER_NAME).propagate is False


async def test_nothing_is_written_to_stdout(http, log_stream, capsys):
    async with http() as client:
        await call(client, "sec-basic", "search_tenders", limit=1)
    assert capsys.readouterr().out == ""

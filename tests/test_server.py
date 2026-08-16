"""What a client sees over the wire, and a snapshot of the tool contract.

These go through a real `ClientSession` on in-memory streams rather than calling the server
object directly, because the parts under test here — protocol version, cache directives,
serialised schemas — only exist once a response has been through the protocol layer.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from maple_procure import server
from maple_procure.tools import TOOL_ORDER

SNAPSHOT = Path(__file__).parent / "snapshots" / "tools.json"
UPDATE_ENV = "UPDATE_SNAPSHOTS"


def serialise(tools) -> list[dict]:
    return [tool.model_dump(by_alias=True, exclude_none=True, mode="json") for tool in tools]


def described(tools) -> dict[str, str]:
    return {tool.name: tool.description or "" for tool in tools}


# --- protocol ---------------------------------------------------------------------------


async def test_the_session_negotiates_the_spec_revision_we_target(connected):
    async with connected() as client:
        assert client.protocol_version == "2026-07-28"


async def test_tools_are_listed_in_a_deterministic_order(connected):
    async with connected() as client:
        result = await client.list_tools()
    assert [tool.name for tool in result.tools] == list(TOOL_ORDER)


async def test_the_order_is_stable_across_calls(connected):
    async with connected() as client:
        first = await client.list_tools()
        second = await client.list_tools()
    assert [tool.name for tool in first.tools] == [tool.name for tool in second.tools]


async def test_the_tool_list_carries_cache_directives(connected):
    # Required on the 2026-07-28 wire (SEP-2549), and what lets a client cache the list.
    async with connected() as client:
        result = await client.list_tools()
    assert result.ttl_ms == server.TOOLS_LIST_TTL_MS
    assert result.cache_scope == "public"


async def test_discovery_carries_the_same_cache_directives(connected):
    async with connected() as client:
        result = await client.discover()
    assert result.ttl_ms == server.TOOLS_LIST_TTL_MS
    assert result.cache_scope == "public"


async def test_the_server_tells_clients_how_to_use_the_results(connected):
    # The instructions are the only guidance a model gets before it picks a tool.
    async with connected() as client:
        instructions = client.instructions
    assert instructions is not None
    assert "notice_url" in instructions and "notes" in instructions


async def test_a_tool_call_round_trips_structured_content(connected):
    async with connected() as client:
        result = await client.call_tool("search_tenders", {"limit": 1})
    assert not result.is_error
    assert result.structured_content["row_count"] == 1
    assert result.structured_content["rows"][0]["notice_url"]


def test_cache_hints_only_name_methods_this_server_answers():
    # `CacheHint` validation rejects unknown methods at construction, so building the server
    # is the assertion. A typo here would otherwise be a silent no-op.
    assert set(server.CACHE_HINTS) == {"tools/list", "server/discover"}
    server.build_server("unused.sqlite")


# --- the tool contract ------------------------------------------------------------------


async def test_the_tool_schemas_match_the_committed_snapshot(connected):
    """A tool description or schema changing is a deliberate, reviewable diff.

    Descriptions are prompt engineering: an accidental edit changes which tool a model picks,
    and nothing else in the suite would notice. Regenerate with:

        UPDATE_SNAPSHOTS=1 uv run pytest tests/test_server.py
    """
    async with connected() as client:
        current = serialise((await client.list_tools()).tools)
    if os.environ.get(UPDATE_ENV):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
        pytest.skip(f"snapshot rewritten at {SNAPSHOT}")
    assert current == json.loads(SNAPSHOT.read_text()), (
        "the tool contract changed. If that was intended, regenerate with "
        f"`{UPDATE_ENV}=1 uv run pytest tests/test_server.py` and review the diff."
    )


async def test_every_tool_says_what_it_is_not_for(connected):
    # One clear purpose per tool: the descriptions have to disambiguate the confusable pairs
    # (open notices vs awards, individual awards vs totals) or a model will guess.
    async with connected() as client:
        descriptions = described((await client.list_tools()).tools)
    assert "search_awards" in descriptions["search_tenders"]
    assert "search_tenders" in descriptions["search_awards"]
    assert "summarize_spend" in descriptions["search_awards"]
    assert "search_awards" in descriptions["summarize_spend"]


async def test_the_pii_argument_is_documented_as_gated(connected):
    async with connected() as client:
        tools = (await client.list_tools()).tools
    schema = next(tool.input_schema for tool in tools if tool.name == "get_tender")
    contact = schema["properties"]["include_contact"]
    assert contact["default"] is False
    assert "pii" in contact["description"]


async def test_limits_are_capped_in_the_schema_not_only_in_the_code(connected):
    # A model reading the schema should never propose limit=5000 in the first place.
    async with connected() as client:
        tools = (await client.list_tools()).tools
    capped = 0
    for tool in tools:
        for name in ("limit", "top_n"):
            if name in tool.input_schema["properties"]:
                assert tool.input_schema["properties"][name]["maximum"] == 100
                capped += 1
    assert capped == 3, "expected limit on both searches and top_n on summarize_spend"


async def test_the_award_tools_warn_about_undisclosed_values_up_front(connected):
    # The gap has to be in the description, not only in the result: a model choosing this tool
    # should already know the totals are partial.
    async with connected() as client:
        descriptions = described((await client.list_tools()).tools)
    assert "disclose no dollar figure" in descriptions["search_awards"]
    assert "floor" in descriptions["summarize_spend"]

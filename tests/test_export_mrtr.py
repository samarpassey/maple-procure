"""MRTR: the same confirmation gate, asked as a question instead of passed as a string.

Spec `2026-07-28` replaced server-initiated elicitation with Multi Round-Trip Requests — the
server returns `input_required`, the client retries the original call with the answer. This
path is optional: it needs the client to declare form elicitation, and `test_export.py` covers
what happens when it does not.

What matters here is that the optional path is not a weaker one. It redeems the same handle, so
it inherits single use, expiry and payload binding, and anything short of an explicit yes still
writes nothing.
"""

from __future__ import annotations

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import ElicitResult

from maple_procure import scopes
from maple_procure.tools import errors, mrtr

REFS = ["cb-51-20733894", "WS5357559463-Doc5367064519"]


def written_files(export_dir):
    return sorted(p.name for p in export_dir.glob("*")) if export_dir.exists() else []


@pytest.fixture
def exporter():
    with scopes.granted({scopes.READ, scopes.EXPORT}, subject="writer") as granted:
        yield granted


# --- MRTR: the same gate, asked as a question ------------------------------------------------


async def test_a_client_with_elicitation_is_asked_instead_of_handed_a_handle(
    connected, export_dir, exporter
):
    async with connected(elicitation=True) as client:
        result = await client.call_tool(
            "export_report", {"tender_refs": REFS}, allow_input_required=True
        )
    assert result.result_type == "input_required"
    assert mrtr.CONFIRM_KEY in (result.input_requests or {})
    assert written_files(export_dir) == [], "asking must not write"


async def test_a_client_without_elicitation_gets_the_handle_path(connected, exporter):
    async with connected() as client:
        result = await client.call_tool("export_report", {"tender_refs": REFS})
    assert result.structured_content["export"]["confirm_handle"]


async def test_accepting_the_prompt_writes(connected, export_dir, exporter):
    async with connected(elicitation=True) as client:
        asked = await client.call_tool(
            "export_report", {"tender_refs": REFS}, allow_input_required=True
        )
        done = await client.call_tool(
            "export_report",
            {"tender_refs": REFS},
            input_responses={
                mrtr.CONFIRM_KEY: ElicitResult(action="accept", content={"confirm": True})
            },
            request_state=asked.request_state,
        )
    assert done.structured_content["export"]["approved_by"] == "elicitation"
    assert len(written_files(export_dir)) == 1


@pytest.mark.parametrize(
    "answer",
    [
        ElicitResult(action="decline"),
        ElicitResult(action="cancel"),
        ElicitResult(action="accept", content={"confirm": False}),
        ElicitResult(action="accept", content={}),
    ],
)
async def test_anything_short_of_yes_writes_nothing(connected, export_dir, exporter, answer):
    # The default has to be "do not write" — a malformed or empty answer is not consent.
    async with connected(elicitation=True) as client:
        asked = await client.call_tool(
            "export_report", {"tender_refs": REFS}, allow_input_required=True
        )
        done = await client.call_tool(
            "export_report",
            {"tender_refs": REFS},
            input_responses={mrtr.CONFIRM_KEY: answer},
            request_state=asked.request_state,
        )
    assert done.structured_content["export"]["written"] is False
    assert written_files(export_dir) == []


async def test_an_elicited_confirmation_is_also_single_use(connected, export_dir, exporter):
    accept = ElicitResult(action="accept", content={"confirm": True})
    async with connected(elicitation=True) as client:
        asked = await client.call_tool(
            "export_report", {"tender_refs": REFS}, allow_input_required=True
        )
        arguments = {"tender_refs": REFS}
        await client.call_tool(
            "export_report",
            arguments,
            input_responses={mrtr.CONFIRM_KEY: accept},
            request_state=asked.request_state,
        )
        with pytest.raises(MCPError) as raised:
            await client.call_tool(
                "export_report",
                arguments,
                input_responses={mrtr.CONFIRM_KEY: accept},
                request_state=asked.request_state,
            )
    assert raised.value.code == errors.CONFIRMATION_INVALID
    assert len(written_files(export_dir)) == 1, "a replayed answer must not write twice"

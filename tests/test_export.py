"""The confirmation gate: the one thing in this project that must not be circumventable.

`.claude/rules/tools.md`: it must be impossible to make `export_report` write on a single call,
on any client, under any argument combination. `.claude/rules/tests.md` §5 adds that these
assert on the **filesystem**, not on what the tool said it did — a tool that reports
`written: false` while writing is exactly the failure worth catching.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from mcp.shared.exceptions import MCPError

from maple_procure import scopes
from maple_procure.tools import errors
from maple_procure.tools.export import MAX_EXPORT_REFS

REFS = ["cb-51-20733894", "WS5357559463-Doc5367064519"]
MISSING_REF = "NOT-A-REAL-REFERENCE"


def written_files(export_dir):
    return sorted(p.name for p in export_dir.glob("*")) if export_dir.exists() else []


async def export(mcp_server, **arguments):
    return (await mcp_server.call_tool("export_report", arguments)).structured_content


@pytest.fixture
def exporter():
    """Scopes for a caller allowed to export."""
    with scopes.granted({scopes.READ, scopes.EXPORT}, subject="writer") as granted:
        yield granted


# --- nothing writes on the first call ------------------------------------------------------


async def test_a_first_call_writes_no_file(mcp_server, export_dir, exporter):
    await export(mcp_server, tender_refs=REFS)
    assert written_files(export_dir) == []


async def test_a_first_call_says_it_wrote_nothing(mcp_server, exporter):
    payload = await export(mcp_server, tender_refs=REFS)
    assert payload["export"]["written"] is False


async def test_a_first_call_returns_the_document_it_would_write(mcp_server, exporter):
    payload = await export(mcp_server, tender_refs=REFS)
    assert REFS[0] in payload["export"]["preview"]


async def test_the_preview_tells_the_model_to_ask_before_confirming(mcp_server, exporter):
    payload = await export(mcp_server, tender_refs=REFS)
    assert any("Ask the user first" in note for note in payload["notes"])


async def test_no_argument_combination_writes_on_one_call(mcp_server, export_dir, exporter):
    # The rule is absolute, so try the shapes someone might hope would shortcut it.
    for arguments in (
        {"tender_refs": REFS},
        {"tender_refs": REFS, "format": "csv"},
        {"tender_refs": REFS, "confirm_handle": None},
        {"tender_refs": REFS, "format": "markdown", "confirm_handle": ""},
    ):
        try:
            await export(mcp_server, **arguments)
        except MCPError:
            pass  # a refusal is also "did not write"
    assert written_files(export_dir) == []


# --- the second call writes ----------------------------------------------------------------


async def test_the_confirmed_call_writes_exactly_one_file(mcp_server, export_dir, exporter):
    handle = (await export(mcp_server, tender_refs=REFS))["export"]["confirm_handle"]
    payload = await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    assert payload["export"]["written"] is True
    assert len(written_files(export_dir)) == 1


async def test_the_written_file_holds_the_previewed_content(mcp_server, export_dir, exporter):
    preview = await export(mcp_server, tender_refs=REFS)
    handle = preview["export"]["confirm_handle"]
    payload = await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    assert Path(payload["export"]["path"]).read_text() == preview["export"]["preview"]


async def test_csv_is_written_as_csv(mcp_server, export_dir, exporter):
    handle = (await export(mcp_server, tender_refs=REFS, format="csv"))["export"]["confirm_handle"]
    payload = await export(mcp_server, tender_refs=REFS, format="csv", confirm_handle=handle)
    assert payload["export"]["path"].endswith(".csv")
    assert written_files(export_dir)[0].endswith(".csv")


async def test_the_result_still_carries_provenance(mcp_server, exporter):
    payload = await export(mcp_server, tender_refs=REFS)
    assert payload["as_of"] and payload["source_file"]


async def test_references_with_no_notice_are_reported_not_dropped(mcp_server, exporter):
    payload = await export(mcp_server, tender_refs=[*REFS, MISSING_REF])
    assert payload["export"]["not_found"] == [MISSING_REF]
    assert MISSING_REF in payload["export"]["preview"]


# --- the handle's four properties ------------------------------------------------------------


async def test_a_replayed_handle_is_rejected(mcp_server, export_dir, exporter):
    handle = (await export(mcp_server, tender_refs=REFS))["export"]["confirm_handle"]
    await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    with pytest.raises(MCPError) as raised:
        await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    assert raised.value.code == errors.CONFIRMATION_INVALID
    assert len(written_files(export_dir)) == 1, "a replay must not produce a second file"


async def test_a_handle_bound_to_other_content_is_rejected(mcp_server, export_dir, exporter):
    handle = (await export(mcp_server, tender_refs=REFS))["export"]["confirm_handle"]
    with pytest.raises(MCPError) as raised:
        await export(mcp_server, tender_refs=REFS[:1], confirm_handle=handle)
    assert raised.value.code == errors.CONFIRMATION_INVALID
    assert written_files(export_dir) == []


async def test_changing_only_the_format_invalidates_the_handle(mcp_server, export_dir, exporter):
    handle = (await export(mcp_server, tender_refs=REFS))["export"]["confirm_handle"]
    with pytest.raises(MCPError):
        await export(mcp_server, tender_refs=REFS, format="csv", confirm_handle=handle)
    assert written_files(export_dir) == []


async def test_an_invented_handle_is_rejected(mcp_server, export_dir, exporter):
    with pytest.raises(MCPError) as raised:
        await export(mcp_server, tender_refs=REFS, confirm_handle="v1.obviously-made-up")
    assert raised.value.code == errors.CONFIRMATION_INVALID
    assert written_files(export_dir) == []


async def test_a_handle_from_another_caller_is_rejected(mcp_server, export_dir, exporter):
    handle = (await export(mcp_server, tender_refs=REFS))["export"]["confirm_handle"]
    with scopes.granted({scopes.READ, scopes.EXPORT}, subject="someone-else"):
        with pytest.raises(MCPError) as raised:
            await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    assert raised.value.code == errors.CONFIRMATION_INVALID
    assert written_files(export_dir) == []


async def test_an_expired_handle_is_rejected(clocked_server, export_dir, exporter):
    server, advance = clocked_server
    handle = (await export(server, tender_refs=REFS))["export"]["confirm_handle"]
    advance(301.0)
    with pytest.raises(MCPError) as raised:
        await export(server, tender_refs=REFS, confirm_handle=handle)
    assert raised.value.code == errors.CONFIRMATION_INVALID
    assert "expired" in raised.value.message
    assert written_files(export_dir) == []


async def test_a_handle_still_works_just_before_it_expires(clocked_server, export_dir, exporter):
    server, advance = clocked_server
    handle = (await export(server, tender_refs=REFS))["export"]["confirm_handle"]
    advance(299.0)
    await export(server, tender_refs=REFS, confirm_handle=handle)
    assert len(written_files(export_dir)) == 1


# --- the export scope --------------------------------------------------------------------


async def test_without_the_export_scope_there_is_not_even_a_preview(mcp_server, export_dir):
    with scopes.granted({scopes.READ, scopes.PII}, subject="analyst"):
        with pytest.raises(MCPError) as raised:
            await export(mcp_server, tender_refs=REFS)
    assert raised.value.code == errors.FORBIDDEN
    assert written_files(export_dir) == []


async def test_a_handle_cannot_be_redeemed_after_losing_the_scope(mcp_server, export_dir):
    with scopes.granted({scopes.READ, scopes.EXPORT}, subject="writer"):
        handle = (await export(mcp_server, tender_refs=REFS))["export"]["confirm_handle"]
    with scopes.granted({scopes.READ}, subject="writer"):
        with pytest.raises(MCPError) as raised:
            await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    assert raised.value.code == errors.FORBIDDEN
    assert written_files(export_dir) == []


# --- what may not reach a file ---------------------------------------------------------------


async def test_an_export_never_contains_contact_details(mcp_server, export_dir):
    # Even for a caller holding every scope: a report outlives the call, so contacts must not
    # be reachable through it by any route.
    with scopes.granted({scopes.READ, scopes.PII, scopes.EXPORT}, subject="everything"):
        preview = await export(mcp_server, tender_refs=REFS)
        handle = preview["export"]["confirm_handle"]
        payload = await export(mcp_server, tender_refs=REFS, confirm_handle=handle)
    body = Path(payload["export"]["path"]).read_text()
    assert "@" not in body
    assert "contact" not in body.lower()


async def test_a_reference_cannot_steer_the_path(mcp_server, export_dir, exporter):
    # Filenames come from a timestamp and a hash; caller input never reaches the path.
    nasty = "../../etc/passwd"
    handle = (await export(mcp_server, tender_refs=[nasty]))["export"]["confirm_handle"]
    payload = await export(mcp_server, tender_refs=[nasty], confirm_handle=handle)
    written = Path(payload["export"]["path"])
    assert written.parent == export_dir
    assert written.name.startswith("maple-report-")


# --- arguments -------------------------------------------------------------------------------


async def test_an_unknown_format_is_an_invalid_argument(mcp_server, export_dir, exporter):
    with pytest.raises(MCPError) as raised:
        await export(mcp_server, tender_refs=REFS, format="pdf")
    assert raised.value.code == errors.INVALID_ARGUMENT
    assert written_files(export_dir) == []


@pytest.mark.parametrize(
    "refs",
    [
        pytest.param([], id="none"),
        pytest.param(["  ", ""], id="blank-only"),
        pytest.param([f"REF-{n}" for n in range(MAX_EXPORT_REFS + 1)], id="over-the-cap"),
    ],
)
async def test_unusable_reference_lists_are_refused(mcp_server, exporter, refs):
    with pytest.raises(MCPError) as raised:
        await export(mcp_server, tender_refs=refs)
    assert raised.value.code == errors.INVALID_ARGUMENT


async def test_duplicate_references_are_collapsed(mcp_server, exporter):
    payload = await export(mcp_server, tender_refs=[REFS[0], REFS[0], REFS[0]])
    assert payload["row_count"] == 1

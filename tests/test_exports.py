"""Rendering, which the confirmation gate quietly depends on.

If `render` were not deterministic, the hash taken at preview would differ from the hash taken
at confirmation and no export could ever be confirmed. So byte-stability is not a nicety here,
it is what makes the feature work at all.
"""

from __future__ import annotations

import csv
import io

import pytest

from maple_procure import exports, tenders

REFS = ["cb-51-20733894", "WS5357559463-Doc5367064519"]


@pytest.fixture
def rendered(conn):
    result, missing = tenders.get_tenders(conn, [*REFS, "NOT-A-REF"])
    return result, missing


# --- determinism -----------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", exports.FORMATS)
def test_rendering_the_same_data_twice_is_byte_identical(rendered, fmt):
    result, missing = rendered
    first = exports.render(result.rows, missing, result.provenance, fmt)
    second = exports.render(result.rows, missing, result.provenance, fmt)
    assert exports.content_hash(first) == exports.content_hash(second)


def test_the_document_carries_no_wall_clock(rendered):
    # A "generated at" line would change the hash between the two calls and break confirmation.
    result, missing = rendered
    body = exports.render(result.rows, missing, result.provenance, exports.MARKDOWN)
    assert "generated at" not in body.lower()


def test_csv_line_endings_do_not_vary_by_platform(rendered):
    result, missing = rendered
    body = exports.render(result.rows, missing, result.provenance, exports.CSV)
    assert "\r\n" not in body


def test_different_content_hashes_differently(rendered):
    result, missing = rendered
    full = exports.render(result.rows, missing, result.provenance, exports.MARKDOWN)
    fewer = exports.render(result.rows[:1], missing, result.provenance, exports.MARKDOWN)
    assert exports.content_hash(full) != exports.content_hash(fewer)


def test_the_format_changes_the_hash(rendered):
    result, missing = rendered
    md = exports.render(result.rows, missing, result.provenance, exports.MARKDOWN)
    as_csv = exports.render(result.rows, missing, result.provenance, exports.CSV)
    assert exports.content_hash(md) != exports.content_hash(as_csv)


# --- content ---------------------------------------------------------------------------------


def test_the_report_states_when_the_data_was_ingested(rendered):
    result, missing = rendered
    body = exports.render(result.rows, missing, result.provenance, exports.MARKDOWN)
    assert result.provenance.as_of in body


def test_the_report_carries_the_licence_attribution(rendered):
    # Required by the Open Government Licence, and the file outlives the conversation.
    result, missing = rendered
    body = exports.render(result.rows, missing, result.provenance, exports.MARKDOWN)
    assert exports.ATTRIBUTION in body


def test_missing_references_are_named_in_both_formats(rendered):
    result, missing = rendered
    for fmt in exports.FORMATS:
        assert "NOT-A-REF" in exports.render(result.rows, missing, result.provenance, fmt)


def test_csv_is_parseable_and_has_a_row_per_notice(rendered):
    result, missing = rendered
    body = exports.render(result.rows, missing, result.provenance, exports.CSV)
    rows = list(csv.reader(io.StringIO(body)))
    assert rows[0] == list(exports.COLUMNS)
    assert len(rows) == 1 + len(result.rows) + len(missing)


def test_no_contact_column_can_appear(rendered):
    assert not [column for column in exports.COLUMNS if "contact" in column]


# --- format and filenames ----------------------------------------------------------------------


@pytest.mark.parametrize("given", ["markdown", "MARKDOWN", " csv ", "Csv"])
def test_formats_are_accepted_case_and_space_insensitively(given):
    assert exports.normalise_format(given) in exports.FORMATS


@pytest.mark.parametrize("given", ["pdf", "", "  ", "md"])
def test_an_unsupported_format_raises(given):
    with pytest.raises(ValueError, match="format must be one of"):
        exports.normalise_format(given)


def test_a_filename_is_built_only_from_server_values():
    name = exports.filename(exports.MARKDOWN, "deadbeef" * 8)
    assert name.startswith("maple-report-") and name.endswith(".md")
    assert "/" not in name and ".." not in name


def test_writing_lands_inside_the_configured_directory(tmp_path):
    path = exports.write_report(tmp_path / "out", "body", exports.MARKDOWN, "abcd1234" * 8)
    assert path.parent == tmp_path / "out"
    assert path.read_text() == "body"

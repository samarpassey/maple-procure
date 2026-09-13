"""Tests for the caller-argument helpers.

These are the safety boundary, which is why they get their own file: FTS5 MATCH and LIKE both
have syntax that parameter binding does not neutralise, so the escaping here is what stands
between a caller's text and the query. Split out of `test_db.py` alongside `arguments.py`.
"""

from __future__ import annotations

import pytest

from maple_procure import arguments, db


class TestFtsQuery:
    def test_words_are_quoted_and_anded(self):
        assert arguments.fts_query("snow removal") == '"snow" AND "removal"'

    def test_fts_operators_are_reduced_to_search_terms(self, conn):
        # `NEAR`, `*` and a stray quote are FTS5 syntax. They must become data, not syntax —
        # a query that raises OperationalError here is a query the user could have crafted.
        hostile = 'NEAR(a b) OR "unclosed * ^title:'
        conn.execute(
            "SELECT count(*) FROM tenders_fts WHERE tenders_fts MATCH ?",
            (arguments.fts_query(hostile),),
        )

    def test_input_with_no_words_raises_rather_than_matching_everything(self):
        with pytest.raises(ValueError, match="no searchable words"):
            arguments.fts_query("!!! ***")


class TestLikeEscaping:
    def test_wildcards_in_user_input_are_escaped(self):
        assert arguments.like_contains("100%") == "%100\\%%"
        assert arguments.like_literal("a_b") == "a\\_b"

    def test_a_wildcard_search_matches_literally(self, conn):
        # Without escaping, '%' would match every supplier in the table.
        rows = conn.execute(
            "SELECT count(*) FROM awards WHERE supplier_name LIKE ? ESCAPE '\\'",
            (arguments.like_contains("%"),),
        ).fetchone()[0]
        assert rows == 0


class TestValueHelpers:
    @pytest.mark.parametrize(
        ("given", "expected"), [("Services", "SRV"), ("srv", "SRV"), ("*GD", "GD"), ("gd", "GD")]
    )
    def test_category_accepts_labels_and_codes(self, given, expected):
        assert arguments.category_code(given) == expected

    def test_an_unknown_category_passes_through_uppercased(self):
        assert arguments.category_code("*newcode") == "NEWCODE"

    def test_a_bare_date_is_widened_to_the_end_of_the_day(self):
        assert arguments.end_of_day("2026-09-01") == "2026-09-01T23:59:59"

    def test_a_timestamp_is_left_alone(self):
        assert arguments.end_of_day("2026-09-01T13:00:00") == "2026-09-01T13:00:00"

    @pytest.mark.parametrize(
        ("given", "expected"), [(None, db.DEFAULT_LIMIT), (0, 1), (5, 5), (10_000, db.MAX_LIMIT)]
    )
    def test_limits_are_clamped(self, given, expected):
        assert arguments.clamp_limit(given) == expected


class TestIsoDate:
    """A date filter that cannot be honoured must raise, not quietly match the wrong rows.

    Dates are compared as text, so an unvalidated value does not fail — it returns a wrong
    answer with full provenance attached, which reads as authoritative. These are the three
    shapes that used to get through.
    """

    @pytest.mark.parametrize("given", ["2026-09-01", "2026-01-31", "2024-02-29"])
    def test_a_real_date_passes_through_unchanged(self, given):
        assert arguments.iso_date(given, "closing_before") == given

    @pytest.mark.parametrize("given", ["banana", "", "2026", "01-09-2026", "20260901"])
    def test_text_that_is_not_a_date_raises(self, given):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            arguments.iso_date(given, "closing_before")

    @pytest.mark.parametrize("given", ["2026-13-45", "2026-02-30", "2026-00-10"])
    def test_a_date_shaped_impossibility_raises(self, given):
        # The half that matters: `2026-02-30` looks fine to a reader and never existed.
        with pytest.raises(ValueError, match="not a real calendar date"):
            arguments.iso_date(given, "closing_before")

    def test_the_message_names_the_argument_that_was_wrong(self):
        # The reader is usually a model deciding what to tell a user.
        with pytest.raises(ValueError, match="since"):
            arguments.iso_date("nope", "since")

    def test_a_timestamp_is_not_accepted(self):
        # Deliberate: every description promises YYYY-MM-DD, and one format is the contract.
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            arguments.iso_date("2026-09-01T13:00:00", "closing_before")

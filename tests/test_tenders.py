"""Tests for the tender queries, against the committed 50-row fixture.

Expected counts were hand-counted from `tests/fixtures/sample_tenders.csv`, not produced by
running the code under test.
"""

from __future__ import annotations

import pytest

from maple_procure import tenders

TENDER_ROWS = 50
BLANK_REGION_TENDERS = 7
CONSTRUCTION_TENDERS = 6
GOODS_TENDERS = 22


class TestSearchTenders:
    def test_results_carry_provenance_and_a_citable_url_column(self, conn):
        payload = tenders.search_tenders(conn).as_dict()
        assert payload["as_of"] and payload["source_file"]
        assert "notice_url" in payload["rows"][0]

    def test_no_filters_returns_one_page_and_says_what_it_withheld(self, conn):
        result = tenders.search_tenders(conn, limit=5)
        assert result.total_matches == TENDER_ROWS
        assert result.row_count == 5
        assert result.withheld == TENDER_ROWS - 5

    def test_keyword_search_finds_a_known_notice(self, conn):
        result = tenders.search_tenders(conn, keywords="fertilizer")
        assert result.total_matches >= 1
        assert any("Fertilizer" in row["title"] for row in result.rows)

    def test_multiple_keywords_narrow_rather_than_widen(self, conn):
        one = tenders.search_tenders(conn, keywords="construction").total_matches
        two = tenders.search_tenders(conn, keywords="construction halifax").total_matches
        assert two <= one

    def test_unmatchable_keywords_return_nothing_rather_than_everything(self, conn):
        assert tenders.search_tenders(conn, keywords="zzzznotaword").total_matches == 0

    def test_a_category_filter_matches_whole_codes_only(self, conn):
        # `GD` is a substring of `SRVTGD`; a naive LIKE would return 23 here instead of 22.
        assert tenders.search_tenders(conn, category="Goods").total_matches == GOODS_TENDERS

    def test_a_category_label_and_its_code_agree(self, conn):
        by_label = tenders.search_tenders(conn, category="Construction").total_matches
        by_code = tenders.search_tenders(conn, category="CNST").total_matches
        assert by_label == by_code == CONSTRUCTION_TENDERS

    def test_a_region_filter_reports_the_tenders_it_could_not_see(self, conn):
        result = tenders.search_tenders(conn, region="Canada")
        assert result.coverage["region_unspecified_excluded"] == BLANK_REGION_TENDERS
        assert all("Canada" in row["regions_of_delivery"] for row in result.rows)

    def test_no_region_filter_makes_no_exclusion_claim(self, conn):
        assert "region_unspecified_excluded" not in tenders.search_tenders(conn).coverage

    def test_closing_before_a_bare_date_includes_that_whole_day(self, conn):
        # Closing dates are stored with a time; a naive `<= '2026-09-01'` would drop them all.
        closing = conn.execute(
            "SELECT min(closing_date) FROM tenders WHERE closing_date IS NOT NULL"
        ).fetchone()[0]
        assert tenders.search_tenders(conn, closing_before=closing[:10]).total_matches >= 1

    @pytest.mark.parametrize("given", ["banana", "2026-13-45", "2026-02-30"])
    def test_an_unusable_closing_before_raises_rather_than_filtering_on_it(self, conn, given):
        # `closing_date <= 'banana'` is true of every row and `2026-02-30` of some of them, so
        # without this the caller gets a confident wrong answer instead of an error.
        with pytest.raises(ValueError):
            tenders.search_tenders(conn, closing_before=given)

    def test_filters_combine(self, conn):
        both = tenders.search_tenders(conn, category="Construction", region="Canada")
        assert both.total_matches <= CONSTRUCTION_TENDERS


class TestGetTender:
    def reference(self, conn):
        return conn.execute("SELECT reference_number FROM tenders LIMIT 1").fetchone()[0]

    def test_a_known_reference_returns_one_full_record(self, conn):
        result = tenders.get_tender(conn, self.reference(conn))
        assert result.row_count == 1
        assert result.rows[0]["description"] is not None

    def test_an_unknown_reference_returns_no_rows_and_still_carries_provenance(self, conn):
        result = tenders.get_tender(conn, "NOT-A-REAL-REFERENCE")
        assert result.rows == []
        assert result.as_dict()["as_of"]

    def test_contacts_are_absent_by_default(self, conn):
        row = tenders.get_tender(conn, self.reference(conn)).rows[0]
        assert not [key for key in row if "contact" in key.lower()]

    def test_contacts_appear_only_when_explicitly_asked_for(self, conn):
        result = tenders.get_tender(conn, self.reference(conn), include_contact=True)
        assert result.rows[0]["contact"]["contact_email"]
        assert result.coverage["contact_included"] is True

    def test_include_contact_cannot_be_passed_positionally(self, conn):
        with pytest.raises(TypeError):
            tenders.get_tender(conn, self.reference(conn), True)  # noqa: FBT003

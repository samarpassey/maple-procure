"""Tests for the award queries, against the committed 50-row fixture.

The figures in `TestSummarizeSpend` are the reconciliation test named in `.claude/rules/tests.md`.
They were computed by hand from `tests/fixtures/sample_awards.csv` by a method that shares no
code with the query layer, then hard-coded here. Regenerating them by running the code under
test would leave this file asserting only that the code agrees with itself.
"""

from __future__ import annotations

import pytest

from maple_procure import awards

AWARD_ROWS = 50
VALUED_ROWS = 31  # rows with a usable figure in any currency

CAD_ROWS = 44
CAD_VALUED = 30
CAD_UNVALUED = 14
CAD_TOTAL = 88_116_710.11
CAD_BUYERS = 11
TOP_BUYER = "Department of Public Works and Government Services (PSPC)"
TOP_BUYER_COUNT = 17
TOP_BUYER_TOTAL = 67_566_661.79
CURRENCY_ROWS = {"CAD": 44, "unspecified": 5, "USD": 1}


class TestSearchAwards:
    def test_results_carry_provenance_and_a_citable_url_column(self, conn):
        payload = awards.search_awards(conn).as_dict()
        assert payload["as_of"] and payload["source_file"]
        assert "notice_url" in payload["rows"][0]

    def test_a_supplier_filter_matches_a_substring_of_the_legal_name(self, conn):
        result = awards.search_awards(conn, supplier="Adaptovate")
        assert result.total_matches >= 1
        assert all("Adaptovate" in row["supplier_name"] for row in result.rows)

    def test_awards_report_how_many_matched_rows_have_no_dollar_figure(self, conn):
        result = awards.search_awards(conn, limit=5)
        assert result.total_matches == AWARD_ROWS
        assert result.coverage["unvalued_rows"] == AWARD_ROWS - VALUED_ROWS

    def test_a_since_filter_excludes_earlier_awards(self, conn):
        latest = conn.execute("SELECT max(award_date) FROM awards").fetchone()[0]
        result = awards.search_awards(conn, since=latest[:10])
        assert result.total_matches >= 1
        assert all(row["award_date"] >= latest[:10] for row in result.rows)

    def test_keyword_search_reaches_the_award_text(self, conn):
        assert awards.search_awards(conn, keywords="services").total_matches >= 1


class TestPeriodFilters:
    """Both ends of the period are validated, and the failure modes differ by end.

    An unusable `since` used to match nothing and an unusable `until` everything — so the same
    typo produced "no awards in that period" on one argument and the whole file on the other.
    """

    @pytest.mark.parametrize("argument", ["since", "until"])
    @pytest.mark.parametrize("given", ["banana", "2026-13-45", "2026-02-30"])
    def test_an_unusable_bound_raises_rather_than_filtering_on_it(self, conn, argument, given):
        with pytest.raises(ValueError):
            awards.search_awards(conn, **{argument: given})

    def test_summarize_spend_validates_its_period_too(self, conn):
        # The worst case of the three: a $0 total that reads as "they spent nothing".
        with pytest.raises(ValueError):
            awards.summarize_spend(conn, since="banana")


class TestSummarizeSpend:
    def test_totals_reconcile_with_the_hand_computed_fixture(self, conn):
        result = awards.summarize_spend(conn, group_by="buyer", top_n=CAD_BUYERS)
        assert result.coverage["valued_rows"] == CAD_VALUED
        assert sum(row["total_value"] for row in result.rows) == pytest.approx(CAD_TOTAL)
        assert result.total_matches == CAD_BUYERS

    def test_the_largest_buyer_matches_the_hand_computed_figure(self, conn):
        top = awards.summarize_spend(conn, group_by="buyer", top_n=1).rows[0]
        assert top["group_value"] == TOP_BUYER
        assert top["award_count"] == TOP_BUYER_COUNT
        assert top["total_value"] == pytest.approx(TOP_BUYER_TOTAL)

    def test_undisclosed_amounts_are_counted_not_summed_as_zero(self, conn):
        coverage = awards.summarize_spend(conn).coverage
        assert coverage["unvalued_rows"] == CAD_UNVALUED
        assert coverage["valued_rows"] + coverage["unvalued_rows"] == CAD_ROWS

    def test_every_summary_says_which_currency_it_totalled_and_what_it_skipped(self, conn):
        coverage = awards.summarize_spend(conn).coverage
        assert coverage["currency"] == "CAD"
        assert coverage["rows_by_currency"] == CURRENCY_ROWS

    def test_a_different_currency_is_totalled_separately(self, conn):
        usd = awards.summarize_spend(conn, currency="USD").coverage
        assert usd["valued_rows"] + usd["unvalued_rows"] == CURRENCY_ROWS["USD"]

    def test_rows_with_no_stated_currency_are_reachable(self, conn):
        blank = awards.summarize_spend(conn, currency=awards.UNSPECIFIED).coverage
        assert blank["valued_rows"] + blank["unvalued_rows"] == CURRENCY_ROWS["unspecified"]

    def test_currencies_are_never_summed_together(self, conn):
        cad = awards.summarize_spend(conn, currency="CAD").coverage
        usd = awards.summarize_spend(conn, currency="USD").coverage
        assert cad["valued_rows"] + usd["valued_rows"] <= VALUED_ROWS

    def test_a_period_filter_narrows_the_scope(self, conn):
        latest = conn.execute("SELECT max(award_date) FROM awards").fetchone()[0]
        recent = awards.summarize_spend(conn, since=latest[:10]).coverage
        assert sum(recent["rows_by_currency"].values()) < AWARD_ROWS

    def test_grouping_by_supplier_and_category_works(self, conn):
        for group_by in ("supplier", "category"):
            result = awards.summarize_spend(conn, group_by=group_by)
            assert result.rows and result.coverage["group_by"] == group_by

    def test_an_unsupported_grouping_is_refused(self, conn):
        with pytest.raises(ValueError, match="group_by must be one of"):
            awards.summarize_spend(conn, group_by="buyer_name; DROP TABLE awards")

    def test_top_n_truncation_is_reported(self, conn):
        result = awards.summarize_spend(conn, group_by="buyer", top_n=2)
        assert result.row_count == 2
        assert result.withheld == CAD_BUYERS - 2

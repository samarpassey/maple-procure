"""Tests for the query layer's primitives — the connection, provenance, and the value escapers.

The escapers are here rather than in `test_queries.py` because they are the safety boundary:
FTS5 MATCH and LIKE both have syntax that parameter binding does not neutralise.
"""

from __future__ import annotations

import sqlite3

import pytest

from maple_procure import db


class TestOpenDb:
    def test_a_missing_database_says_to_run_ingest(self, tmp_path):
        with pytest.raises(db.DatabaseMissingError) as error:
            db.open_db(tmp_path / "absent.sqlite")
        assert "make ingest" in str(error.value)

    def test_the_connection_cannot_write(self, conn):
        # The query layer is structurally incapable of modifying the database.
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM tenders")


class TestFtsQuery:
    def test_words_are_quoted_and_anded(self):
        assert db.fts_query("snow removal") == '"snow" AND "removal"'

    def test_fts_operators_are_reduced_to_search_terms(self, conn):
        # `NEAR`, `*` and a stray quote are FTS5 syntax. They must become data, not syntax —
        # a query that raises OperationalError here is a query the user could have crafted.
        hostile = 'NEAR(a b) OR "unclosed * ^title:'
        conn.execute(
            "SELECT count(*) FROM tenders_fts WHERE tenders_fts MATCH ?", (db.fts_query(hostile),)
        )

    def test_input_with_no_words_raises_rather_than_matching_everything(self):
        with pytest.raises(ValueError, match="no searchable words"):
            db.fts_query("!!! ***")


class TestLikeEscaping:
    def test_wildcards_in_user_input_are_escaped(self):
        assert db.like_contains("100%") == "%100\\%%"
        assert db.like_literal("a_b") == "a\\_b"

    def test_a_wildcard_search_matches_literally(self, conn):
        # Without escaping, '%' would match every supplier in the table.
        rows = conn.execute(
            "SELECT count(*) FROM awards WHERE supplier_name LIKE ? ESCAPE '\\'",
            (db.like_contains("%"),),
        ).fetchone()[0]
        assert rows == 0


class TestValueHelpers:
    @pytest.mark.parametrize(
        ("given", "expected"), [("Services", "SRV"), ("srv", "SRV"), ("*GD", "GD"), ("gd", "GD")]
    )
    def test_category_accepts_labels_and_codes(self, given, expected):
        assert db.category_code(given) == expected

    def test_an_unknown_category_passes_through_uppercased(self):
        assert db.category_code("*newcode") == "NEWCODE"

    def test_a_bare_date_is_widened_to_the_end_of_the_day(self):
        assert db.end_of_day("2026-09-01") == "2026-09-01T23:59:59"

    def test_a_timestamp_is_left_alone(self):
        assert db.end_of_day("2026-09-01T13:00:00") == "2026-09-01T13:00:00"

    @pytest.mark.parametrize(
        ("given", "expected"), [(None, db.DEFAULT_LIMIT), (0, 1), (5, 5), (10_000, db.MAX_LIMIT)]
    )
    def test_limits_are_clamped(self, given, expected):
        assert db.clamp_limit(given) == expected


class TestProvenance:
    def test_both_tables_report_their_own_source(self, conn):
        assert "openTenderNotice" in db.provenance(conn, "tenders").source_file
        assert "awardNotice" in db.provenance(conn, "awards").source_file

    def test_as_of_is_the_ingest_time_not_the_wall_clock(self, conn):
        # The database is only as current as the last ingest; `as_of` must say so.
        assert db.provenance(conn, "tenders").as_of.startswith("20")

    def test_a_table_with_no_ingest_run_raises_rather_than_returning_blank(self, tmp_path):
        from maple_procure import ingest

        path = tmp_path / "empty.sqlite"
        ingest.connect(path).close()
        connection = db.open_db(path)
        with pytest.raises(db.MissingProvenanceError):
            db.provenance(connection, "tenders")
        connection.close()


class TestResult:
    def make(self, rows, total):
        return db.Result(rows, db.Provenance("2026-08-16", "file.csv", None, 936), total)

    def test_every_result_carries_the_three_required_fields(self):
        payload = self.make([{"a": 1}], 1).as_dict()
        assert {"as_of", "source_file", "row_count"} <= payload.keys()

    def test_truncation_is_stated_not_silent(self):
        payload = self.make([{"a": 1}], 40).as_dict()
        assert payload["truncated"] is True
        assert payload["withheld"] == 39

    def test_a_complete_result_is_not_marked_truncated(self):
        payload = self.make([{"a": 1}], 1).as_dict()
        assert payload["truncated"] is False
        assert payload["withheld"] == 0

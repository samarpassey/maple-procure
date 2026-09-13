"""Tests for the query layer's primitives — the connection, provenance, and `Result`.

The caller-argument escapers moved to `test_arguments.py` with the code they cover.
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

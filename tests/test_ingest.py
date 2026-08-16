"""Ingest tests, run entirely against committed fixtures — no network.

The CSV is where untrusted input enters the system, so the drift guard gets the most
attention here.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from maple_procure import ingest
from maple_procure.sources import AWARDS_CURRENT_FY, OPEN_TENDERS

FIXTURES = Path(__file__).parent / "fixtures"
TENDERS = FIXTURES / "sample_tenders.csv"
AWARDS = FIXTURES / "sample_awards.csv"


@pytest.fixture
def db(tmp_path):
    connection = ingest.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


def load(connection, source, path):
    return ingest.ingest_source(connection, source, ingest.local_download(path))


@pytest.fixture
def loaded(db):
    load(db, OPEN_TENDERS, TENDERS)
    load(db, AWARDS_CURRENT_FY, AWARDS)
    db.commit()
    return db


def rewrite_header(source_path: Path, target: Path, mutate) -> Path:
    rows = list(csv.reader(source_path.open(encoding="utf-8-sig", newline="")))
    rows[0] = mutate(rows[0])
    with target.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)
    return target


class TestSchemaDrift:
    def test_a_renamed_required_column_fails_the_load(self, db, tmp_path):
        broken = rewrite_header(
            TENDERS,
            tmp_path / "renamed.csv",
            lambda header: [
                "tenderClosingDate-RENAMED" if c.startswith("tenderClosingDate") else c
                for c in header
            ],
        )
        with pytest.raises(ingest.SchemaDriftError) as error:
            load(db, OPEN_TENDERS, broken)
        assert "tenderClosingDate" in str(error.value)

    def test_a_dropped_required_column_fails_the_load(self, db, tmp_path):
        broken = rewrite_header(
            TENDERS,
            tmp_path / "dropped.csv",
            lambda header: [c for c in header if not c.startswith("referenceNumber")],
        )
        with pytest.raises(ingest.SchemaDriftError):
            load(db, OPEN_TENDERS, broken)

    def test_the_error_names_the_files_to_update(self, db, tmp_path):
        broken = rewrite_header(
            TENDERS, tmp_path / "d2.csv", lambda h: [c for c in h if not c.startswith("gsin-")]
        )
        with pytest.raises(ingest.SchemaDriftError) as error:
            load(db, OPEN_TENDERS, broken)
        assert "sources.py" in str(error.value) and "DATA.md" in str(error.value)

    def test_an_added_column_is_reported_but_does_not_fail(self, db, tmp_path):
        extended = rewrite_header(TENDERS, tmp_path / "added.csv", lambda h: [*h, "brandNewField"])
        result = load(db, OPEN_TENDERS, extended)
        assert "brandNewField" in result.unknown_columns
        assert result.row_count > 0


class TestLoading:
    def test_tenders_and_awards_both_load(self, loaded):
        assert loaded.execute("SELECT count(*) FROM tenders").fetchone()[0] == 50
        assert loaded.execute("SELECT count(*) FROM awards").fetchone()[0] == 50

    def test_ingest_is_idempotent(self, db):
        first = load(db, OPEN_TENDERS, TENDERS)
        second = load(db, OPEN_TENDERS, TENDERS)
        assert first.row_count == second.row_count
        assert db.execute("SELECT count(*) FROM tenders").fetchone()[0] == 50

    def test_dates_are_normalised_to_iso(self, loaded):
        dates = loaded.execute(
            "SELECT publication_date FROM tenders WHERE publication_date IS NOT NULL"
        ).fetchall()
        assert dates
        assert all(len(d[0]) in (10, 19) and d[0][4] == "-" for d in dates)

    def test_category_codes_are_translated_to_labels(self, loaded):
        labels = {
            row[0]
            for row in loaded.execute(
                "SELECT category FROM tenders WHERE category IS NOT NULL"
            ).fetchall()
        }
        assert labels
        assert not any("*" in label for label in labels)

    def test_full_text_search_finds_a_known_title_word(self, loaded):
        title = loaded.execute(
            "SELECT title FROM tenders WHERE title IS NOT NULL LIMIT 1"
        ).fetchone()[0]
        word = max(title.split(), key=len).strip(".,()").lower()
        hits = loaded.execute(
            "SELECT count(*) FROM tenders_fts WHERE tenders_fts MATCH ?", (word,)
        ).fetchone()[0]
        assert hits >= 1


class TestPiiSeparation:
    def test_contacts_are_not_in_the_tenders_table(self, loaded):
        columns = {row[1] for row in loaded.execute("PRAGMA table_info(tenders)")}
        assert not {c for c in columns if "contact" in c.lower()}

    def test_contacts_land_in_their_own_table(self, loaded):
        count = loaded.execute("SELECT count(*) FROM tender_contacts").fetchone()[0]
        assert count > 0

    def test_every_contact_row_joins_back_to_a_tender(self, loaded):
        orphans = loaded.execute(
            "SELECT count(*) FROM tender_contacts c "
            "LEFT JOIN tenders t USING (reference_number) WHERE t.reference_number IS NULL"
        ).fetchone()[0]
        assert orphans == 0


class TestProvenance:
    def test_a_run_is_recorded_for_each_source(self, loaded):
        names = {r[0] for r in loaded.execute("SELECT source_name FROM ingest_runs")}
        assert names == {OPEN_TENDERS.name, AWARDS_CURRENT_FY.name}

    def test_the_run_carries_a_hash_and_a_row_count(self, loaded):
        sha, rows = loaded.execute(
            "SELECT sha256, row_count FROM ingest_runs WHERE source_name = ?",
            (OPEN_TENDERS.name,),
        ).fetchone()
        assert len(sha) == 64
        assert rows == 50

    def test_reingesting_replaces_rather_than_appends_the_run(self, db):
        load(db, OPEN_TENDERS, TENDERS)
        load(db, OPEN_TENDERS, TENDERS)
        count = db.execute(
            "SELECT count(*) FROM ingest_runs WHERE source_name = ?", (OPEN_TENDERS.name,)
        ).fetchone()[0]
        assert count == 1


class TestAwardValues:
    def test_award_value_is_never_zero(self, loaded):
        # Zero means "not disclosed" in this data; it must be NULL, not counted in totals.
        zeros = loaded.execute("SELECT count(*) FROM awards WHERE award_value = 0").fetchone()[0]
        assert zeros == 0

    def test_award_value_matches_an_independently_computed_expectation(self, loaded):
        """Reconciliation: recompute from the raw CSV a different way than production does."""
        expected = 0
        with AWARDS.open(encoding="utf-8-sig", newline="") as handle:
            for raw in csv.DictReader(handle):
                amounts = []
                for column in (
                    "totalContractValue-valeurTotaleContrat",
                    "contractAmount-montantContrat",
                ):
                    try:
                        amounts.append(float(raw[column]))
                    except (TypeError, ValueError):
                        amounts.append(0.0)
                if any(a > 0 for a in amounts):
                    expected += 1
        actual = loaded.execute(
            "SELECT count(*) FROM awards WHERE award_value IS NOT NULL"
        ).fetchone()[0]
        assert actual == expected


def test_notice_urls_are_built_only_for_resolvable_reference_prefixes(loaded):
    rows = loaded.execute("SELECT reference_number, notice_url FROM tenders").fetchall()
    for reference, url in rows:
        if url is None:
            assert not reference.startswith(("MX-", "cb-", "WS"))
        else:
            assert url.startswith("https://canadabuys.canada.ca/")
            assert url.endswith(reference)


def test_connect_is_safe_to_call_twice(tmp_path):
    path = tmp_path / "twice.sqlite"
    ingest.connect(path).close()
    connection = ingest.connect(path)
    tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    connection.close()
    assert {"tenders", "awards", "tender_contacts", "ingest_runs"} <= tables

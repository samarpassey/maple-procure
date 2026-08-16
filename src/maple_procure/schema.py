"""SQLite schema, generated from the field specs in `mapping.py`.

`reference_number` is the primary key on both tables. Verified against the live files:
936 open tenders and 2,751 award notices, zero duplicate reference numbers in either.
Amendments do not reuse a reference number — each amendment is published as its own notice,
distinguished by `amendment_type`. See docs/DATA.md.
"""

from __future__ import annotations

from .mapping import AWARD_FIELDS, CONTACT_FIELDS, TENDER_FIELDS, Field, names

PROVENANCE_DDL = """
CREATE TABLE IF NOT EXISTS ingest_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name     TEXT    NOT NULL UNIQUE,
    source_url      TEXT    NOT NULL,
    last_modified   TEXT,
    sha256          TEXT    NOT NULL,
    byte_count      INTEGER NOT NULL,
    row_count       INTEGER NOT NULL,
    skipped_rows    INTEGER NOT NULL DEFAULT 0,
    unknown_columns TEXT,
    ingested_at     TEXT    NOT NULL
);
"""

INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_tenders_closing  ON tenders(closing_date);
CREATE INDEX IF NOT EXISTS idx_tenders_buyer    ON tenders(buyer_name);
CREATE INDEX IF NOT EXISTS idx_tenders_category ON tenders(category_code);
CREATE INDEX IF NOT EXISTS idx_awards_date      ON awards(award_date);
CREATE INDEX IF NOT EXISTS idx_awards_supplier  ON awards(supplier_name);
CREATE INDEX IF NOT EXISTS idx_awards_buyer     ON awards(buyer_name);
"""

# Columns mirrored into the full-text indexes, per table.
FTS_COLUMNS = {
    "tenders_fts": ("title", "description", "buyer_name", "gsin_description"),
    "awards_fts": ("title", "description", "supplier_name", "buyer_name"),
}
FTS_SOURCE_TABLE = {"tenders_fts": "tenders", "awards_fts": "awards"}


def table_ddl(table: str, fields: tuple[Field, ...], *, primary_key: str) -> str:
    width = max(len(f.name) for f in fields)
    lines = [
        f"    {f.name:<{width}} {f.sql_type}" + (" PRIMARY KEY" if f.name == primary_key else "")
        for f in fields
    ]
    return f"CREATE TABLE IF NOT EXISTS {table} (\n" + ",\n".join(lines) + "\n);"


def fts_ddl(name: str) -> str:
    columns = ",\n".join(f"    {c}" for c in FTS_COLUMNS[name])
    return (
        f"CREATE VIRTUAL TABLE IF NOT EXISTS {name} USING fts5(\n"
        f"    reference_number UNINDEXED,\n{columns},\n"
        f"    tokenize = 'porter unicode61'\n);"
    )


def ddl() -> str:
    """The full schema. Contacts are a separate table so no query can return PII by accident."""
    return "\n\n".join(
        [
            PROVENANCE_DDL.strip(),
            table_ddl("tenders", TENDER_FIELDS, primary_key="reference_number"),
            table_ddl("tender_contacts", CONTACT_FIELDS, primary_key="reference_number"),
            table_ddl("awards", AWARD_FIELDS, primary_key="reference_number"),
            INDEX_DDL.strip(),
            fts_ddl("tenders_fts"),
            fts_ddl("awards_fts"),
        ]
    )


def insert_sql(table: str, fields: tuple[Field, ...]) -> str:
    """Build an INSERT for a table.

    Interpolation here is of module-level constants only — table names and field names from
    the specs above. No caller-supplied value ever reaches this string; row values are always
    bound as parameters.
    """
    columns = names(fields)
    placeholders = ", ".join("?" * len(columns))
    statement = f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
    return statement


def fts_populate_sql(name: str) -> str:
    """Build the INSERT that mirrors a table into its full-text index. Constants only."""
    columns = ("reference_number", *FTS_COLUMNS[name])
    joined = ", ".join(columns)
    statement = f"INSERT INTO {name} ({joined}) SELECT {joined} FROM {FTS_SOURCE_TABLE[name]}"
    return statement

"""Download the CanadaBuys open data files and build the SQLite database.

Run with `make ingest`. Idempotent: running it twice produces the same database.

The CSV is the untrusted input boundary of this system, so it gets the strictest handling.
A missing or renamed required column aborts the load loudly — a silently half-populated
database is worse than no database, because everything downstream would keep answering
questions with quietly wrong data.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sqlite3
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from .mapping import AWARD_FIELDS, CONTACT_FIELDS, TENDER_FIELDS, Field, build_row
from .schema import ddl, fts_populate_sql, insert_sql
from .sources import AWARDS_CURRENT_FY, OPEN_TENDERS, SOURCES, Source

DEFAULT_DB = Path("data/maple.sqlite")
DOWNLOAD_TIMEOUT = 120.0

# CanadaBuys sits behind a WAF with two quirks worth knowing before you debug a 403:
# it rejects httpx's default User-Agent, and it rejects any User-Agent containing a URL —
# so the conventional "Name/version (+https://project.url)" form is refused. We identify
# honestly with a plain product token rather than impersonating a browser. HEAD is also
# refused outright; only GET works.
USER_AGENT = "MapleProcure/0.1"

# Some tender descriptions exceed csv's default 128 KB field cap.
csv.field_size_limit(10_000_000)

Raw = dict[str, str]


class SchemaDriftError(RuntimeError):
    """A source file no longer has the columns this code was written against."""


@dataclass(frozen=True)
class Download:
    path: Path
    sha256: str
    last_modified: str | None
    byte_count: int


@dataclass(frozen=True)
class IngestResult:
    source_name: str
    source_url: str
    row_count: int
    skipped_rows: int
    unknown_columns: list[str]
    download: Download


def check_columns(source: Source, header: Iterable[str]) -> list[str]:
    """Fail on missing required columns; return any columns we did not expect.

    Additions are tolerated — the publisher adds fields periodically and that should not take
    the server down. Removals and renames are fatal, because they are the failure that would
    otherwise fill a column with nulls and go unnoticed.
    """
    present = set(header)
    missing = sorted(source.required - present)
    if missing:
        raise SchemaDriftError(
            f"{source.name}: {len(missing)} required column(s) missing from {source.url}\n"
            f"  missing: {missing}\n"
            "  The published schema has changed. Update src/maple_procure/sources.py and "
            "docs/DATA.md together, then re-run."
        )
    return sorted(c for c in present if c not in source.required)


def fetch(url: str, destination: Path) -> Download:
    """Stream a source file to disk, hashing as it goes."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    request = httpx.stream(
        "GET",
        url,
        timeout=DOWNLOAD_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    with request as response:
        response.raise_for_status()
        last_modified = response.headers.get("last-modified")
        with destination.open("wb") as handle:
            for chunk in response.iter_bytes():
                digest.update(chunk)
                handle.write(chunk)
                total += len(chunk)
    return Download(destination, digest.hexdigest(), last_modified, total)


def local_download(path: Path) -> Download:
    """Treat an already-present file as a download, for tests and offline runs."""
    return Download(path, hashlib.sha256(path.read_bytes()).hexdigest(), None, path.stat().st_size)


def insert_all(
    connection: sqlite3.Connection,
    table: str,
    fields: tuple[Field, ...],
    rows: Iterable[Raw],
    *,
    also: tuple[str, tuple[Field, ...]] | None = None,
) -> tuple[int, int]:
    """Insert rows into `table`, optionally mirroring each into a second table.

    A row with no reference number is skipped rather than inserted with a null key. Returns
    (loaded, skipped).
    """
    statement = insert_sql(table, fields)
    secondary = insert_sql(*also) if also else None
    loaded = skipped = 0
    for raw in rows:
        record = build_row(fields, raw)
        if record[0] is None:
            skipped += 1
            continue
        connection.execute(statement, record)
        if also and secondary:
            extra = build_row(also[1], raw)
            if any(value is not None for value in extra[1:]):
                connection.execute(secondary, extra)
        loaded += 1
    return loaded, skipped


def load_tenders(connection: sqlite3.Connection, rows: Iterable[Raw]) -> tuple[int, int]:
    for table in ("tenders", "tender_contacts", "tenders_fts"):
        connection.execute(f"DELETE FROM {table}")  # noqa: S608
    result = insert_all(
        connection, "tenders", TENDER_FIELDS, rows, also=("tender_contacts", CONTACT_FIELDS)
    )
    connection.execute(fts_populate_sql("tenders_fts"))
    return result


def load_awards(connection: sqlite3.Connection, rows: Iterable[Raw]) -> tuple[int, int]:
    for table in ("awards", "awards_fts"):
        connection.execute(f"DELETE FROM {table}")  # noqa: S608
    result = insert_all(connection, "awards", AWARD_FIELDS, rows)
    connection.execute(fts_populate_sql("awards_fts"))
    return result


LOADERS = {OPEN_TENDERS.name: load_tenders, AWARDS_CURRENT_FY.name: load_awards}


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(ddl())
    return connection


def record_run(connection: sqlite3.Connection, result: IngestResult) -> None:
    """Write the provenance row. This table is the only source of the `as_of` value."""
    connection.execute("DELETE FROM ingest_runs WHERE source_name = ?", (result.source_name,))
    connection.execute(
        "INSERT INTO ingest_runs (source_name, source_url, last_modified, sha256, byte_count, "
        "row_count, skipped_rows, unknown_columns, ingested_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            result.source_name,
            result.source_url,
            result.download.last_modified,
            result.download.sha256,
            result.download.byte_count,
            result.row_count,
            result.skipped_rows,
            "; ".join(result.unknown_columns) or None,
            datetime.now(UTC).isoformat(timespec="seconds"),
        ),
    )


def ingest_source(
    connection: sqlite3.Connection, source: Source, download: Download
) -> IngestResult:
    """Verify columns, load rows, and record provenance for one already-fetched source."""
    with download.path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise SchemaDriftError(f"{source.name}: file is empty")
        unknown = check_columns(source, reader.fieldnames)
        loaded, skipped = LOADERS[source.name](connection, reader)

    result = IngestResult(source.name, source.url, loaded, skipped, unknown, download)
    record_run(connection, result)
    return result


def run(db_path: Path = DEFAULT_DB, work_dir: Path | None = None) -> list[IngestResult]:
    work_dir = work_dir or db_path.parent / "raw"
    work_dir.mkdir(parents=True, exist_ok=True)
    connection = connect(db_path)
    results = []
    try:
        for source in SOURCES:
            print(f"{source.name}: downloading {source.url}", file=sys.stderr)
            download = fetch(source.url, work_dir / f"{source.name}.csv")
            result = ingest_source(connection, source, download)
            connection.commit()
            report(result)
            results.append(result)
    finally:
        connection.close()
    return results


def report(result: IngestResult) -> None:
    skipped = f", skipped {result.skipped_rows}" if result.skipped_rows else ""
    print(f"  loaded {result.row_count:,} rows{skipped}", file=sys.stderr)
    if result.unknown_columns:
        count = len(result.unknown_columns)
        print(f"  note: {count} unread column(s) present, harmless", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the MapleProcure database.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite path")
    args = parser.parse_args()
    results = run(args.db)
    total = sum(r.row_count for r in results)
    print(f"\n{args.db}: {total:,} rows across {len(results)} sources", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

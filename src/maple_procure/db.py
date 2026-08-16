"""Read-side access to the MapleProcure database.

Plain functions over `sqlite3` — no ORM. Two rules hold everywhere in this module and in
`tenders.py` and `awards.py`:

1. **No caller value is ever interpolated into SQL.** Table, index and column names that vary
   come from module-level whitelists in this package; every caller-supplied value is bound as
   a parameter.
2. **No result leaves without provenance.** `Result` cannot be built without a `Provenance`,
   and `provenance()` raises rather than inventing an empty `as_of`.

The connection is opened read-only, so the query layer is incapable of writing to the database
even if a bug tried to.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .sources import AWARDS_CURRENT_FY, CATEGORY_LABELS, OPEN_TENDERS

DEFAULT_DB = Path("data/maple.sqlite")

# Context is finite: a tool that dumps hundreds of rows is a broken tool. Callers that want
# more must ask, and every result reports how many rows it withheld.
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

# Which ingest run backs each table. This is what makes `as_of` per-source rather than global.
SOURCE_NAMES = {"tenders": OPEN_TENDERS.name, "awards": AWARDS_CURRENT_FY.name}

_LABEL_TO_CODE = {label.lower(): code for code, label in CATEGORY_LABELS.items()}

# FTS5 has its own query syntax and parameter binding does NOT protect it: a bare `"` from a
# user is a syntax error and a bare `NEAR` is an operator. Keep word characters only.
_FTS_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


class DatabaseMissingError(RuntimeError):
    """The database file is not there — nobody has run `make ingest`."""


class MissingProvenanceError(RuntimeError):
    """A table was queried whose source has never been ingested.

    Rows without provenance are not an option (CLAUDE.md invariant 3), so this raises instead
    of returning a result with a blank `as_of` that a reader would take on trust.
    """


def open_db(path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    """Open the database read-only. Rows come back as mappings."""
    path = Path(path)
    if not path.exists():
        raise DatabaseMissingError(f"{path} does not exist. Run `make ingest` first.")
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


@dataclass(frozen=True)
class Provenance:
    """Where a result's rows came from and how stale they are.

    `as_of` is the ingest timestamp, not the source's `Last-Modified`: the database is only as
    current as the last `make ingest`, and that is the number a reader must not overestimate.
    The publisher's own timestamp is carried alongside it.
    """

    as_of: str
    source_file: str
    source_last_modified: str | None
    source_row_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "source_file": self.source_file,
            "source_last_modified": self.source_last_modified,
            "source_row_count": self.source_row_count,
        }


def provenance(connection: sqlite3.Connection, table: str) -> Provenance:
    row = connection.execute(
        "SELECT ingested_at, source_url, last_modified, row_count FROM ingest_runs "
        "WHERE source_name = ?",
        (SOURCE_NAMES[table],),
    ).fetchone()
    if row is None:
        raise MissingProvenanceError(
            f"no ingest run recorded for {SOURCE_NAMES[table]!r}; "
            "the database is incomplete. Re-run `make ingest`."
        )
    return Provenance(
        as_of=row["ingested_at"],
        source_file=row["source_url"],
        source_last_modified=row["last_modified"],
        source_row_count=row["row_count"],
    )


@dataclass(frozen=True)
class Result:
    """Rows plus everything needed to say honestly what they do and do not cover.

    `coverage` carries the per-query caveats — how many rows were excluded for having no
    region, no dollar figure, or the wrong currency. Those numbers exist so a caller can state
    the gap rather than present a partial answer as a complete one.
    """

    rows: list[dict[str, Any]]
    provenance: Provenance
    total_matches: int
    coverage: dict[str, Any] = field(default_factory=dict)

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def withheld(self) -> int:
        return max(self.total_matches - len(self.rows), 0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "rows": self.rows,
            "row_count": self.row_count,
            "total_matches": self.total_matches,
            "withheld": self.withheld,
            "truncated": self.withheld > 0,
            **self.provenance.as_dict(),
            "coverage": self.coverage,
        }


class Where:
    """Accumulates parameterised WHERE clauses.

    Clause text is always a literal written in this package. Caller values reach SQL only
    through `params`, which are bound.
    """

    def __init__(self) -> None:
        self.clauses: list[str] = []
        self.params: list[Any] = []

    def add(self, clause: str, *params: Any) -> None:
        self.clauses.append(clause)
        self.params.extend(params)

    def copy(self) -> Where:
        clone = Where()
        clone.clauses = list(self.clauses)
        clone.params = list(self.params)
        return clone

    def sql(self) -> str:
        return " WHERE " + " AND ".join(self.clauses) if self.clauses else ""


def fts_query(keywords: str) -> str:
    """Turn free text into a safe FTS5 MATCH expression.

    Words are extracted and quoted as FTS string literals, then ANDed — so operators and stray
    quotes in the input are data, not syntax. Input with no word characters raises rather than
    falling back to an unfiltered query, which would silently return everything.
    """
    tokens = _FTS_TOKEN.findall(keywords or "")
    if not tokens:
        raise ValueError(f"no searchable words in keywords {keywords!r}")
    return " AND ".join(f'"{token}"' for token in tokens)


def like_contains(value: str) -> str:
    """A parameter for `LIKE ? ESCAPE '\\'` that matches `value` anywhere."""
    return f"%{like_literal(value)}%"


def like_literal(value: str) -> str:
    """Escape LIKE wildcards so a user's `%` matches a literal percent sign."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def category_code(value: str) -> str:
    """Accept either a display label (`Services`) or a raw code (`SRV`, `*SRV`)."""
    cleaned = value.strip()
    return _LABEL_TO_CODE.get(cleaned.lower(), cleaned.lstrip("*").upper())


def end_of_day(value: str) -> str:
    """Widen a bare date so a `<=` bound includes everything on that day.

    Closing dates are stored as `2029-03-31T13:00:00`, so `<= '2029-03-31'` would compare as
    less than every timed value on the day and exclude the lot.
    """
    return f"{value}T23:59:59" if len(value) == 10 else value


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), MAX_LIMIT))


def count(connection: sqlite3.Connection, from_clause: str, where: Where) -> int:
    statement = f"SELECT count(*) FROM {from_clause}{where.sql()}"  # noqa: S608 — constants only
    return int(connection.execute(statement, where.params).fetchone()[0])


def paged(
    connection: sqlite3.Connection,
    *,
    table: str,
    columns: tuple[str, ...],
    where: Where,
    order_by: str,
    limit: int,
    fts: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Run a filtered SELECT plus a matching COUNT. Returns (rows, total matches).

    The count is what lets every result say how many rows it withheld instead of truncating
    silently. Every name interpolated here is a constant from this package.
    """
    from_clause = table
    if fts is not None:
        from_clause = f"{table} JOIN {fts} ON {fts}.reference_number = {table}.reference_number"
    total = count(connection, from_clause, where)
    selected = ", ".join(f"{table}.{column}" for column in columns)
    statement = (
        # noqa placement: every name here is a constant from this package; caller values are
        # bound as parameters below, never interpolated.
        f"SELECT {selected} FROM {from_clause}{where.sql()} ORDER BY {order_by} LIMIT ?"  # noqa: S608
    )
    cursor = connection.execute(statement, [*where.params, limit])
    return [dict(row) for row in cursor], total

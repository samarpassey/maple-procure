"""Queries over award notices for the current fiscal year.

Two facts about this data shape everything here, and both are reported on every result rather
than papered over: roughly 30% of awards disclose no dollar figure, and the file mixes CAD,
USD, EUR and blank currencies. See docs/DATA.md.
"""

from __future__ import annotations

import sqlite3

from .arguments import clamp_limit, end_of_day, fts_query, iso_date, like_contains
from .db import DEFAULT_LIMIT, Result, Where, count, paged, provenance

SUMMARY_COLUMNS = (
    "reference_number",
    "title",
    "supplier_name",
    "award_value",
    "currency",
    "award_date",
    "buyer_name",
    "notice_url",
)

GROUP_COLUMNS = {"buyer": "buyer_name", "supplier": "supplier_name", "category": "category"}
DEFAULT_CURRENCY = "CAD"
UNSPECIFIED = "unspecified"


def _period(since: str | None, until: str | None) -> Where:
    where = Where()
    if since is not None:
        where.add("awards.award_date >= ?", iso_date(since, "since"))
    if until is not None:
        where.add("awards.award_date <= ?", end_of_day(iso_date(until, "until")))
    return where


def _filters(
    keywords: str | None, supplier: str | None, since: str | None, until: str | None
) -> tuple[Where, str | None, str]:
    where = _period(since, until)
    fts: str | None = None
    order = "awards.award_date IS NULL, awards.award_date DESC"
    if keywords is not None:
        fts = "awards_fts"
        where.add("awards_fts MATCH ?", fts_query(keywords))
        order = "bm25(awards_fts)"
    if supplier is not None:
        where.add("awards.supplier_name LIKE ? ESCAPE '\\'", like_contains(supplier))
    return where, fts, order


def _from_clause(fts: str | None) -> str:
    if fts is None:
        return "awards"
    return f"awards JOIN {fts} ON {fts}.reference_number = awards.reference_number"


def search_awards(
    connection: sqlite3.Connection,
    *,
    keywords: str | None = None,
    supplier: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int | None = DEFAULT_LIMIT,
) -> Result:
    """Search award notices — who won what, for how much.

    `award_value` is null wherever the notice disclosed no figure, which is common. The number
    of matched rows in that state is reported as `unvalued_rows`.
    """
    where, fts, order = _filters(keywords, supplier, since, until)
    rows, total = paged(
        connection,
        table="awards",
        columns=SUMMARY_COLUMNS,
        where=where,
        order_by=order,
        limit=clamp_limit(limit),
        fts=fts,
    )
    unvalued = where.copy()
    unvalued.add("awards.award_value IS NULL")
    return Result(
        rows,
        provenance(connection, "awards"),
        total,
        {"unvalued_rows": count(connection, _from_clause(fts), unvalued)},
    )


def _currency_breakdown(connection: sqlite3.Connection, scope: Where) -> dict[str, int]:
    """How the period's rows divide by currency, before any currency filter narrows them."""
    statement = (
        "SELECT currency, count(*) AS n "  # noqa: S608 — the only variable part is `scope`
        f"FROM awards{scope.sql()} GROUP BY currency"
    )
    return {
        (row["currency"] or UNSPECIFIED): row["n"]
        for row in connection.execute(statement, scope.params)
    }


def summarize_spend(
    connection: sqlite3.Connection,
    *,
    group_by: str = "buyer",
    currency: str = DEFAULT_CURRENCY,
    since: str | None = None,
    until: str | None = None,
    top_n: int = 10,
) -> Result:
    """Total disclosed contract value by buyer, supplier or category, for one currency.

    One currency per call — the file mixes CAD, USD, EUR and blanks, and a sum across them
    would be a number that means nothing. Pass `"unspecified"` for the rows that name no
    currency. The whole period's `rows_by_currency` breakdown comes back either way, so the
    caller can see exactly what this total leaves out.

    The total is a floor, never a total: awards disclosing no figure are counted in
    `unvalued_rows` and excluded from the sum rather than added as zero, which would
    understate spend without saying so.
    """
    if group_by not in GROUP_COLUMNS:
        raise ValueError(f"group_by must be one of {sorted(GROUP_COLUMNS)}, not {group_by!r}")
    column = GROUP_COLUMNS[group_by]

    scope = _period(since, until)
    breakdown = _currency_breakdown(connection, scope)

    where = scope.copy()
    if currency == UNSPECIFIED:
        where.add("awards.currency IS NULL")
    else:
        where.add("awards.currency = ?", currency)
    unvalued = where.copy()
    unvalued.add("awards.award_value IS NULL")
    where.add("awards.award_value IS NOT NULL")

    statement = (
        f"SELECT {column} AS group_value, "  # noqa: S608 — `column` comes from GROUP_COLUMNS
        f"count(*) AS award_count, sum(award_value) AS total_value "
        f"FROM awards{where.sql()} GROUP BY {column} ORDER BY total_value DESC LIMIT ?"
    )
    rows = [dict(row) for row in connection.execute(statement, [*where.params, max(1, top_n)])]

    # count(DISTINCT ...) would drop the null group that GROUP BY still emits. This total is
    # what `withheld` is derived from when top_n truncates the ranking.
    groups = connection.execute(
        f"SELECT count(*) FROM (SELECT 1 FROM awards{where.sql()} GROUP BY {column})",  # noqa: S608
        where.params,
    ).fetchone()[0]

    return Result(
        rows,
        provenance(connection, "awards"),
        int(groups),
        {
            "currency": currency,
            "group_by": group_by,
            "valued_rows": count(connection, "awards", where),
            "unvalued_rows": count(connection, "awards", unvalued),
            "rows_by_currency": breakdown,
        },
    )

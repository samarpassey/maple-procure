"""Queries over open tender notices.

Returns `Result` objects; knows nothing about MCP or about auth scopes. See `db.py` for the
two rules that hold throughout: no caller value is interpolated into SQL, and no result exists
without provenance.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .db import (
    DEFAULT_LIMIT,
    Result,
    Where,
    category_code,
    clamp_limit,
    count,
    end_of_day,
    fts_query,
    like_contains,
    like_literal,
    paged,
    provenance,
)
from .mapping import TENDER_FIELDS, names

# Enough to decide whether a notice is worth opening, and no more. `get_tender` returns the
# full record for the one notice the caller settles on.
SUMMARY_COLUMNS = (
    "reference_number",
    "title",
    "buyer_name",
    "closing_date",
    "category",
    "regions_of_delivery",
    "notice_url",
)
FULL_COLUMNS = names(TENDER_FIELDS)
CONTACT_COLUMNS = ("contact_name", "contact_email", "contact_phone")

# Category codes are stored `; `-joined, and `GD` is a substring of `SRVTGD` — so re-delimit
# the stored value and match a whole token, rather than a bare `LIKE '%GD%'`.
CATEGORY_MATCH = (
    "';' || replace(tenders.category_code, '; ', ';') || ';' LIKE '%;' || ? || ';%' ESCAPE '\\'"
)

_FULL_SQL = (
    f"SELECT {', '.join(FULL_COLUMNS)} "  # noqa: S608 — column names are constants from mapping.py
    "FROM tenders WHERE reference_number = ?"
)
_CONTACT_SQL = (
    f"SELECT {', '.join(CONTACT_COLUMNS)} "  # noqa: S608 — constants only
    "FROM tender_contacts WHERE reference_number = ?"
)


def _filters(
    keywords: str | None, category: str | None, region: str | None, closing_before: str | None
) -> tuple[Where, str | None, str]:
    """Build the filters once. Returns (where, FTS table or None, ORDER BY)."""
    where = Where()
    fts: str | None = None
    # Soonest-closing first is the useful default; when there are keywords, relevance wins.
    order = "tenders.closing_date IS NULL, tenders.closing_date ASC"
    if keywords is not None:
        fts = "tenders_fts"
        where.add("tenders_fts MATCH ?", fts_query(keywords))
        order = "bm25(tenders_fts)"
    if category is not None:
        where.add(CATEGORY_MATCH, like_literal(category_code(category)))
    if region is not None:
        where.add("tenders.regions_of_delivery LIKE ? ESCAPE '\\'", like_contains(region))
    if closing_before is not None:
        where.add("tenders.closing_date <= ?", end_of_day(closing_before))
    return where, fts, order


def _from_clause(fts: str | None) -> str:
    if fts is None:
        return "tenders"
    return f"tenders JOIN {fts} ON {fts}.reference_number = tenders.reference_number"


def search_tenders(
    connection: sqlite3.Connection,
    *,
    keywords: str | None = None,
    category: str | None = None,
    region: str | None = None,
    closing_before: str | None = None,
    limit: int | None = DEFAULT_LIMIT,
) -> Result:
    """Search currently open tender notices.

    A `region` filter returns only notices that state that region. 126 of 936 open notices
    leave `regionsOfDelivery` blank in the source and are therefore excluded, so the number of
    them is reported as `region_unspecified_excluded` — to be stated, not swallowed.
    """
    where, fts, order = _filters(keywords, category, region, closing_before)
    rows, total = paged(
        connection,
        table="tenders",
        columns=SUMMARY_COLUMNS,
        where=where,
        order_by=order,
        limit=clamp_limit(limit),
        fts=fts,
    )
    coverage: dict[str, Any] = {}
    if region is not None:
        blank, blank_fts, _ = _filters(keywords, category, None, closing_before)
        blank.add("tenders.regions_of_delivery IS NULL")
        coverage["region_unspecified_excluded"] = count(connection, _from_clause(blank_fts), blank)
    return Result(rows, provenance(connection, "tenders"), total, coverage)


def get_tender(
    connection: sqlite3.Connection, reference_number: str, *, include_contact: bool = False
) -> Result:
    """Fetch one tender notice in full. `rows` holds one record, or none if there is no match.

    `include_contact` returns personal data. It is keyword-only so it can never be switched on
    by a stray positional argument, and this layer does not check scopes — the caller must have
    verified the `pii` scope before passing it. See docs/DECISIONS.md.
    """
    row = connection.execute(_FULL_SQL, (reference_number,)).fetchone()
    rows = [dict(row)] if row is not None else []
    if rows and include_contact:
        contact = connection.execute(_CONTACT_SQL, (reference_number,)).fetchone()
        rows[0]["contact"] = dict(contact) if contact is not None else None
    return Result(
        rows, provenance(connection, "tenders"), len(rows), {"contact_included": include_contact}
    )

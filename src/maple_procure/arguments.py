"""Turning caller-supplied values into safe SQL parameters.

Split out of `db.py`, which was at the file-length cap. The grouping is not arbitrary: these
are the functions that sit between an untrusted argument and a query, and they share one
rule — a value a caller chose reaches SQL only as a bound parameter, never as text spliced
into a statement. `db.py` keeps the connection, `Provenance`, `Result` and `Where`.

Two of these deliberately raise rather than coerce. `fts_query` refuses input with no
searchable words instead of falling back to an unfiltered query, because the failure it is
avoiding is a search that silently returns everything. That is the pattern to follow when
adding to this module: a value that cannot be honoured as written is an error the caller can
fix, not something to guess at.
"""

from __future__ import annotations

import re
from datetime import date as _date

from .db import DEFAULT_LIMIT, MAX_LIMIT
from .sources import CATEGORY_LABELS

# Dates are stored and compared as text, so a value that is not a date still compares rather
# than failing: `closing_date <= 'banana'` is true of every row, `award_date >= 'banana'` is
# true of none, and `2026-02-30` lands somewhere plausible in between. Each returns a wrong
# answer carrying full provenance, which is worse than an error. Anchored, because
# `date.fromisoformat` also accepts `20260331` and week dates, and the tool descriptions
# promise exactly one format.
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")

_LABEL_TO_CODE = {label.lower(): code for code, label in CATEGORY_LABELS.items()}

# FTS5 has its own query syntax and parameter binding does NOT protect it: a bare `"` from a
# user is a syntax error and a bare `NEAR` is an operator. Keep word characters only.
_FTS_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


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


def iso_date(value: str, argument: str) -> str:
    """Check a caller's date is a real `YYYY-MM-DD`, or raise. Returns it unchanged.

    `argument` names the parameter in the message, because the caller is usually a model
    deciding what to tell a user and "closing_before" is actionable where "invalid date" is
    not. The calendar check is the half that matters most: `2026-13-45` is obviously wrong to
    a reader, but `2026-02-30` looks fine and silently filters on a day that never existed.
    """
    if not _ISO_DATE.match(value):
        raise ValueError(f"{argument} must be a date as YYYY-MM-DD, not {value!r}")
    try:
        _date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{argument} is not a real calendar date: {value!r}") from None
    return value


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

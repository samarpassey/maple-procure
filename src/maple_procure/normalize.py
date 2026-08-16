"""Value parsers for CanadaBuys CSV fields.

Everything is normalised once, at ingest, so no query ever has to parse. These functions
are deliberately total: they return None rather than raising, because a malformed value in
one row must not abort a 3,000-row load. Structural problems — a missing column — are what
raise, and that happens in `ingest.check_columns`.
"""

from __future__ import annotations

from datetime import datetime

from .sources import CATEGORY_LABELS

_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%m/%d/%Y")


def text(value: str | None) -> str | None:
    """Trim, and collapse the empty string to None so SQL NULL semantics work."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def date(value: str | None) -> str | None:
    """Parse a date or datetime to an ISO-8601 string.

    Tender closing dates arrive as `2029-03-31T13:00:00` and carry no timezone; the source
    does not publish one. They are stored verbatim as local-to-the-notice wall time. See
    KNOWN_LIMITATIONS.md.
    """
    raw = text(value)
    if raw is None:
        return None
    for fmt in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(raw, fmt)  # noqa: DTZ007 — source has no timezone
        except ValueError:
            continue
        if fmt == "%Y-%m-%d":
            return parsed.date().isoformat()
        return parsed.isoformat()
    return None


def money(value: str | None) -> float | None:
    """Parse a contract amount. Blank, malformed, and negative values become None."""
    raw = text(value)
    if raw is None:
        return None
    cleaned = raw.replace("$", "").replace(",", "").replace(" ", "")
    try:
        amount = float(cleaned)
    except ValueError:
        return None
    return amount if amount >= 0 else None


def multi(value: str | None) -> list[str]:
    """Split a multi-valued field.

    Several fields hold more than one value separated by newlines, each prefixed with `*`
    (for example `*GD\\n*SRV`). Returns the values with the marker stripped.
    """
    raw = text(value)
    if raw is None:
        return []
    parts = (p.strip().lstrip("*").strip() for p in raw.replace("\r", "\n").split("\n"))
    return [p for p in parts if p]


def joined(value: str | None) -> str | None:
    """A multi-valued field flattened to a `; `-separated string for storage and search."""
    parts = multi(value)
    return "; ".join(parts) if parts else None


def category_labels(value: str | None) -> str | None:
    """Map procurement category codes to readable labels.

    The files carry codes like `*GD` and `*SRVTGD`, which mean nothing to a reader or a
    model. Unrecognised codes pass through unchanged rather than being dropped.
    """
    codes = multi(value)
    if not codes:
        return None
    return "; ".join(CATEGORY_LABELS.get(code, code) for code in codes)


def award_value(contract_amount: float | None, total_contract_value: float | None) -> float | None:
    """Pick the single figure to aggregate on.

    Both amount fields are frequently zero — zero means "not disclosed" here, not "free".
    `totalContractValue` is populated more often and includes amendments, so it wins when
    both are present. Rows where neither is usable get None and are excluded from totals
    rather than counted as zero, which would silently understate spend.
    """
    for candidate in (total_contract_value, contract_amount):
        if candidate is not None and candidate > 0:
            return candidate
    return None

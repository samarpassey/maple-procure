"""Rendering a report and putting it on disk. The only code in this project that writes.

Rendered output is **deterministic**: the same notices and the same ingest produce byte-identical
content. That is load-bearing, not tidiness — a confirmation handle is bound to the hash of what
was previewed, so a wall-clock timestamp inside the document would change the hash between the
preview and the confirmed write and no export could ever be confirmed. The document therefore
carries `as_of` (when the data was ingested, which is what a procurement report actually needs)
and never "generated at". The write time lives in the filename and the tool result.

Filenames are derived from a timestamp and a hash, never from caller input, so no argument can
steer a path. The directory is server configuration.
"""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .db import Provenance

MARKDOWN = "markdown"
CSV = "csv"
FORMATS = (MARKDOWN, CSV)

#: Columns written to CSV, in order. Contact fields are absent by construction: this renders
#: `tenders.SUMMARY_COLUMNS`, which the `tender_contacts` table is deliberately not part of.
COLUMNS = (
    "reference_number",
    "title",
    "buyer_name",
    "closing_date",
    "category",
    "regions_of_delivery",
    "notice_url",
)

ATTRIBUTION = "Contains information licensed under the Open Government Licence – Canada."


def normalise_format(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if cleaned not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}, not {value!r}")
    return cleaned


def content_hash(content: str) -> str:
    """What a confirmation is bound to: the exact bytes that would be written."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def render(rows: list[dict[str, Any]], missing: list[str], provenance: Provenance, fmt: str) -> str:
    return _markdown(rows, missing, provenance) if fmt == MARKDOWN else _csv(rows, missing)


def _markdown(rows: list[dict[str, Any]], missing: list[str], provenance: Provenance) -> str:
    lines = [
        f"# Tender notices export ({len(rows)})",
        "",
        f"Data as of {provenance.as_of}, ingested from {provenance.source_file}.",
        "This is a snapshot, not a live feed — check each notice before relying on it.",
        "",
        ATTRIBUTION,
        "",
    ]
    for row in rows:
        lines.append(f"## {row['reference_number']} — {row['title'] or 'Untitled'}")
        lines.append("")
        for label, key in (
            ("Buyer", "buyer_name"),
            ("Closes", "closing_date"),
            ("Category", "category"),
            ("Regions", "regions_of_delivery"),
            ("Notice", "notice_url"),
        ):
            lines.append(f"- **{label}:** {row.get(key) or '—'}")
        lines.append("")
    if missing:
        lines.append("## Not found")
        lines.append("")
        lines.append("No open notice carries these reference numbers:")
        lines.extend(f"- {reference}" for reference in missing)
        lines.append("")
    return "\n".join(lines)


def _csv(rows: list[dict[str, Any]], missing: list[str]) -> str:
    buffer = io.StringIO()
    # Explicit lineterminator: the default is \r\n, which differs by platform in a way that
    # would change the content hash.
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow(
            [row.get(column) if row.get(column) is not None else "" for column in COLUMNS]
        )
    for reference in missing:
        writer.writerow([reference, "NOT FOUND", *[""] * (len(COLUMNS) - 2)])
    return buffer.getvalue()


def filename(fmt: str, digest: str, now: datetime | None = None) -> str:
    """`maple-report-20260816T184000Z-1a2b3c4d.md` — timestamp plus a hash prefix.

    Built entirely from server-side values. Nothing a caller sends reaches the path, so
    `tender_refs` full of `../` is a search that finds nothing rather than a traversal.
    """
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    suffix = "md" if fmt == MARKDOWN else "csv"
    return f"maple-report-{stamp}-{digest[:8]}.{suffix}"


def write_report(directory: Path, content: str, fmt: str, digest: str) -> Path:
    """Write the report and return its path. The single write in the codebase."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename(fmt, digest)
    path.write_text(content, encoding="utf-8")
    return path

"""Saying out loud what a result does not cover.

The query layer already reports the gaps as numbers — `unvalued_rows`,
`region_unspecified_excluded`, `rows_by_currency`, `withheld`. Numbers alone are not enough:
a model reading `{"unvalued_rows": 810}` beside 20 rows of contracts will usually summarise
the 20 and never mention the 810. A sentence in the payload gets repeated; a field gets used.

So every result carries a `notes` list of plain statements about its own limits, and the tool
descriptions tell the model to pass them on. The numbers stay in `coverage` for anything that
wants to compute with them.
"""

from __future__ import annotations

from typing import Any

from ..db import MAX_LIMIT, Result


def _freshness(payload: dict[str, Any]) -> str:
    return (
        f"Data as of {payload['as_of']}, from the last ingest of {payload['source_file']} — "
        "a snapshot, not a live feed. Newer notices may exist."
    )


def _truncation(payload: dict[str, Any], limit_arg: str) -> str:
    return (
        f"Showing {payload['row_count']} of {payload['total_matches']} matches; "
        f"{payload['withheld']} withheld. Narrow the search or raise `{limit_arg}` (max "
        f"{MAX_LIMIT}) — do not describe these rows as the complete set."
    )


def region_note(excluded: int) -> str:
    return (
        f"{excluded} notice(s) matching the other filters state no region at all and were "
        "excluded by the region filter. Whether any of them are relevant is unknowable from "
        "this data."
    )


def unvalued_note(unvalued: int, total: int) -> str:
    if unvalued == 0:
        return f"All {total} matching award(s) disclose a dollar value."
    return (
        f"{unvalued} of the {total} matching award(s) disclose no dollar value; `award_value` "
        "is null for those. They are not zero-value contracts — the amount was withheld."
    )


def spend_notes(coverage: dict[str, Any]) -> list[str]:
    """The two sentences that stop a partial total being read as a complete one."""
    currency = coverage["currency"]
    valued, unvalued = coverage["valued_rows"], coverage["unvalued_rows"]
    notes = [
        f"These totals are a floor, not a complete figure. They sum {valued} {currency} award(s) "
        f"that disclosed an amount; {unvalued} further {currency} award(s) disclosed none and "
        "are excluded rather than counted as zero. Say this when reporting a total."
    ]
    others = {
        name: count
        for name, count in sorted(coverage["rows_by_currency"].items())
        if name != currency
    }
    if others:
        breakdown = ", ".join(f"{count} {name}" for name, count in others.items())
        notes.append(
            f"This period also holds {breakdown} award(s), not included above. No currency "
            "conversion is performed, so ask again per currency rather than adding the totals."
        )
    return notes


def contact_note(*, included: bool, found: bool) -> str:
    if not found:
        return "No such reference number in the open tender notices."
    if included:
        return (
            "Personal data included at the caller's explicit request. Use it only for the "
            "purpose asked for; do not repeat it in summaries that did not call for it."
        )
    return (
        "Buyer contact details are withheld by default. Re-call with `include_contact=true` "
        "if the user actually needs them — it requires the `pii` scope."
    )


def envelope(result: Result, *notes: str, limit_arg: str = "limit") -> dict[str, Any]:
    """The wire payload: the query result, plus what it does not cover, in words.

    `limit_arg` names the argument that would show more rows. `summarize_spend` caps its
    ranking with `top_n`, not `limit`, and a note telling a model to raise an argument the
    tool does not have is worse than no note.
    """
    payload = result.as_dict()
    stated = [_freshness(payload), *notes]
    if payload["truncated"]:
        stated.append(_truncation(payload, limit_arg))
    payload["notes"] = stated
    return payload

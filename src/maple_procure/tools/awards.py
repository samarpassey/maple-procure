"""The two award tools: individual contracts, and totals across them.

Both descriptions lead with the disclosure gap. Roughly 30% of award notices publish no dollar
figure, and the file mixes currencies — a model that does not know that will present a partial
total as a complete one, confidently. See `.claude/rules/tools.md` on why the wording matters.
"""

from __future__ import annotations

from contextlib import closing
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import awards as queries
from ..db import DEFAULT_LIMIT, MAX_LIMIT
from .deps import OpenConnection
from .errors import as_mcp_errors
from .notes import envelope, spend_notes, unvalued_note

SEARCH_AWARDS = """\
Search awarded Canadian federal contracts — who won, for how much, when, and for which buyer.
Use this for a supplier's track record, for what similar work has gone for, or for "who won X".

Not for opportunities still open: `search_tenders` covers notices accepting bids.
For ranked totals rather than individual contracts, use `summarize_spend`.

About 30% of award notices disclose no dollar figure. Those rows come back with `award_value`
null and are counted in `coverage.unvalued_rows` — that is a withheld amount, not a free
contract. Read `notes` and pass on what it says."""

SUMMARIZE_SPEND = """\
Rank total disclosed contract value by buyer, supplier or category. Use for "who spends most
on X", "which suppliers earn the most", or comparing buyers over a period.

For the individual contracts behind a total, use `search_awards`.

Two things make every total a floor rather than a true total, and both are reported on the
result: awards that disclosed no amount are excluded rather than counted as zero, and only one
currency is summed per call because the source mixes CAD, USD and EUR with no conversion. The
`notes` field states both in words — repeat them when you report a figure. A total presented
as complete is wrong."""

_SINCE = Field(
    default=None,
    description="Only awards dated on or after this date, as YYYY-MM-DD.",
)
_UNTIL = Field(
    default=None,
    description="Only awards dated on or before this date, as YYYY-MM-DD. The whole day counts.",
)


def register(server: MCPServer, open_connection: OpenConnection) -> None:
    @server.tool(name="search_awards", description=SEARCH_AWARDS)
    @as_mcp_errors
    def search_awards(
        keywords: Annotated[
            str | None,
            Field(
                default=None,
                description=(
                    "Words that must ALL appear in the award title, description, buyer or "
                    "supplier name. Keyword matching only, no synonyms. More words narrow the "
                    "search; if nothing comes back, use fewer. To filter by who won, prefer "
                    "`supplier`."
                ),
            ),
        ] = None,
        supplier: Annotated[
            str | None,
            Field(
                default=None,
                description=(
                    "Match suppliers whose legal name contains this text, e.g. 'Deloitte'. "
                    "Partial names work; legal names in the source often carry suffixes like "
                    "'Inc.' or 'LLP', so a shorter fragment matches more."
                ),
            ),
        ] = None,
        since: Annotated[str | None, _SINCE] = None,
        until: Annotated[str | None, _UNTIL] = None,
        limit: Annotated[
            int,
            Field(
                default=DEFAULT_LIMIT,
                ge=1,
                le=MAX_LIMIT,
                description=f"Rows to return, 1–{MAX_LIMIT}. Defaults to {DEFAULT_LIMIT}.",
            ),
        ] = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        with closing(open_connection()) as connection:
            result = queries.search_awards(
                connection,
                keywords=keywords,
                supplier=supplier,
                since=since,
                until=until,
                limit=limit,
            )
        return envelope(
            result, unvalued_note(result.coverage["unvalued_rows"], result.total_matches)
        )

    @server.tool(name="summarize_spend", description=SUMMARIZE_SPEND)
    @as_mcp_errors
    def summarize_spend(
        group_by: Annotated[
            str,
            Field(
                default="buyer",
                description=(
                    "What to rank. 'buyer' for the government department awarding the "
                    "contracts, 'supplier' for the company winning them, 'category' for the "
                    "kind of procurement."
                ),
            ),
        ] = "buyer",
        currency: Annotated[
            str,
            Field(
                default=queries.DEFAULT_CURRENCY,
                description=(
                    "The single currency to total, e.g. 'CAD' (the default and 92% of rows), "
                    "'USD', 'EUR', or 'unspecified' for awards naming no currency. Amounts are "
                    "never converted or combined. Every result reports the period's full "
                    "currency split so you can see what was left out."
                ),
            ),
        ] = queries.DEFAULT_CURRENCY,
        since: Annotated[str | None, _SINCE] = None,
        until: Annotated[str | None, _UNTIL] = None,
        top_n: Annotated[
            int,
            Field(default=10, ge=1, le=MAX_LIMIT, description="How many groups to rank."),
        ] = 10,
    ) -> dict[str, Any]:
        with closing(open_connection()) as connection:
            result = queries.summarize_spend(
                connection,
                group_by=group_by,
                currency=currency,
                since=since,
                until=until,
                top_n=top_n,
            )
        return envelope(result, *spend_notes(result.coverage), limit_arg="top_n")

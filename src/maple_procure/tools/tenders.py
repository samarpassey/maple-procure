"""The two tender tools: find open notices, then read one in full.

The descriptions here are prompt engineering, not documentation — they are the only thing a
model sees when choosing between these and the award tools. Each says what it is *for*, what
it is *not* for, and where the data lets you down. See `.claude/rules/tools.md`.
"""

from __future__ import annotations

from contextlib import closing
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import scopes
from .. import tenders as queries
from ..db import DEFAULT_LIMIT, MAX_LIMIT
from .deps import OpenConnection
from .errors import as_mcp_errors
from .notes import contact_note, envelope, region_note

SEARCH_TENDERS = """\
Search open Canadian federal tender notices — solicitations still accepting bids. Use this for
"what can we bid on", "which contracts are coming up", or to find work in a field or region.

Not for contracts already awarded: `search_awards` covers who won what, for how much.

Results are ordered soonest-closing first, or by relevance when `keywords` is given. Cite the
`notice_url` when a row has one — about 5% are null, because legacy reference numbers do not
resolve on the current site and a null is preferred to a link that 404s. Quote the reference
number instead for those; do not construct a URL. Read the `notes` field and pass on what it
says; it states what this result does not cover."""

GET_TENDER = """\
Fetch one open tender notice in full by its exact reference number: complete description,
dates, category, trade agreements and buyer.

Use after `search_tenders` has found a notice worth reading. This does not search — the
reference number must match exactly, and an unknown one returns no rows rather than an error.

Buyer contact details are personal data and are withheld by default. Set `include_contact` to
true only when the user has actually asked how to reach the buyer; the call is refused without
the `pii` scope."""

_KEYWORDS = Field(
    default=None,
    description=(
        "Words that must ALL appear in the notice title, description or buyer name. Keyword "
        "matching only — it has no idea about synonyms, so 'snow removal' will not find a "
        "notice titled 'winter maintenance'. Extra words only narrow the search; if nothing "
        "comes back, try fewer and broader words. Operators like OR, NEAR and quoted phrases "
        "are treated as ordinary words, not syntax."
    ),
)
_CATEGORY = Field(
    default=None,
    description=(
        "Procurement category. One of: Goods, Services, Construction, Services related to goods."
    ),
)
_REGION = Field(
    default=None,
    description=(
        "Province, territory or region of delivery, e.g. 'Ontario'. Matches notices that name "
        "that region. 126 open notices state no region at all and are excluded — the count is "
        "reported back, so mention it rather than implying the result is exhaustive."
    ),
)
_CLOSING_BEFORE = Field(
    default=None,
    description=(
        "Return only notices closing on or before this date, as YYYY-MM-DD. The whole day is "
        "included. Closing times in the source carry no timezone, so do not convert them."
    ),
)
_LIMIT = Field(
    default=DEFAULT_LIMIT,
    ge=1,
    le=MAX_LIMIT,
    description=f"Rows to return, 1–{MAX_LIMIT}. Defaults to {DEFAULT_LIMIT}.",
)


def register(server: MCPServer, open_connection: OpenConnection) -> None:
    @server.tool(name="search_tenders", description=SEARCH_TENDERS)
    @as_mcp_errors
    def search_tenders(
        keywords: Annotated[str | None, _KEYWORDS] = None,
        category: Annotated[str | None, _CATEGORY] = None,
        region: Annotated[str | None, _REGION] = None,
        closing_before: Annotated[str | None, _CLOSING_BEFORE] = None,
        limit: Annotated[int, _LIMIT] = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        with closing(open_connection()) as connection:
            result = queries.search_tenders(
                connection,
                keywords=keywords,
                category=category,
                region=region,
                closing_before=closing_before,
                limit=limit,
            )
        excluded = result.coverage.get("region_unspecified_excluded")
        return envelope(result, *([region_note(excluded)] if excluded else []))

    @server.tool(name="get_tender", description=GET_TENDER)
    @as_mcp_errors
    def get_tender(
        reference_number: Annotated[
            str,
            Field(
                description=(
                    "The notice's exact reference number, as returned by `search_tenders` — "
                    "for example 'MX-2026-12345'. Not a title or a keyword."
                )
            ),
        ],
        include_contact: Annotated[
            bool,
            Field(
                default=False,
                description=(
                    "Include the buyer's name, email and phone. This is personal data: set it "
                    "true only when the user has asked how to contact the buyer, never "
                    "speculatively. Requires the `pii` scope; without it the call fails."
                ),
            ),
        ] = False,
    ) -> dict[str, Any]:
        # The query layer will return contacts to anyone who asks. This is the check.
        if include_contact:
            scopes.require(scopes.PII)
        with closing(open_connection()) as connection:
            result = queries.get_tender(
                connection, reference_number, include_contact=include_contact
            )
        return envelope(result, contact_note(included=include_contact, found=bool(result.rows)))

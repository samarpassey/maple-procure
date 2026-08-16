# Known limitations

Everything here is true of the code as it stands. Anything fixed moves out of this file in the
same commit as the fix.

**Status: components 0–2 of 8 complete.** Data ingest and the query layer work. No MCP tools,
no server and no auth are implemented yet — the queries are Python functions, callable only
from Python.

## Data coverage

- **Federal only.** CanadaBuys covers federal procurement. Provincial, municipal, health and
  education tenders are not included, and those are the majority of Canadian public-sector
  procurement by volume.
- **Current activity only.** Open tenders plus award notices for fiscal year 2026-27. Earlier
  fiscal years and the 2009–2022 legacy datasets are not ingested.
- **Not real-time.** The database is as current as the last `make ingest`. Source files refresh
  once daily (07:00–08:30 ET). Every tool result reports its `as_of` timestamp; treat that as the
  truth, not the wall clock.
- **English only.** The source is bilingual; `-fra` columns are dropped at ingest. French-language
  queries will underperform.
- **No attachment contents.** Tender documents are linked but not downloaded or indexed. Answers
  are drawn from titles, descriptions and structured fields only.

## Personal data

- **Holding back the contacts table is not a complete guarantee.** Contact details are stored
  separately from notices and gated behind the `pii` scope, but the source's free-text
  description fields sometimes contain email addresses and phone numbers inline. A description
  returned by a tool can therefore include personal data that the contacts gate never sees.
  Detecting and redacting inline contact details in free text is not implemented.

## Search

- **Keyword, not semantic.** SQLite FTS5. It does not match synonyms — a search for "snow removal"
  will not surface a notice titled "winter maintenance services".
- **All search words must appear.** Keywords are ANDed, so adding a word can only narrow a search,
  never broaden it. Operators are not supported: `NEAR`, `OR` and quoted phrases from the caller
  are treated as ordinary search words, not syntax.

## Auth and deployment

- **Static bearer tokens, not OAuth.** Scopes are real and enforced, but there is no
  authorization server, no token rotation, and no per-user identity.
- **No rate limiting.**
- **Not threat-modelled against a hostile user.** No adversarial testing has been done.

## Human-in-the-loop

- **MRTR requires client support.** On clients that do not implement Multi Round-Trip Requests,
  `export_report` falls back to the two-call confirm-handle flow. The write is gated either way,
  but the in-client prompt only appears on clients that support it.

## Correctness

- **Only 70.6% of awards carry a dollar figure.** Both amount fields are zero on most rows, and
  zero means "not disclosed" rather than "free". 810 of 2,751 FY2026-27 awards have no usable
  value and are excluded from totals. Any spend figure is a floor, not a total, and the tools
  report how many rows they were able to value.
- **Mixed and missing currencies.** 2,527 awards are CAD, 178 have no currency at all, 42 are
  USD and 4 EUR. No conversion is performed; totals are reported per currency.
- **5% of tenders have no working notice link.** Canonical URLs are built from the reference
  number and resolve for `MX-`, `cb-` and `WS` prefixes. Legacy `PW-` and `SSC-` references
  404 on the modern site, so those rows carry no URL rather than a broken one.
- **Region filters miss 126 open tenders** whose `regionsOfDelivery` is blank in the source. The
  filter excludes them and reports the count as `region_unspecified_excluded`, so the gap is
  visible in the result — but a region search still cannot tell you whether any of those 126 are
  relevant to it.
- **Closing times have no timezone.** The source publishes `2029-03-31T13:00:00` with no offset,
  so times are stored exactly as given and should not be compared across zones.
- **Amendments are separate notices.** Each amendment has its own reference number and is tagged
  `Original` / `Amendment` / `Termination`. Counting notices is not the same as counting
  contracts, and the tools count notices.

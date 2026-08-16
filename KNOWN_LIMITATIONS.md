# Known limitations

Everything here is true of the code as it stands. Anything fixed moves out of this file in the
same commit as the fix.

**Status: component 0 of 8 complete.** The scaffold exists; no tools are implemented yet. The
list below is the set of limitations the finished design accepts by choice — it will grow as
implementation surfaces real ones.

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

## Search

- **Keyword, not semantic.** SQLite FTS5. It does not match synonyms — a search for "snow removal"
  will not surface a notice titled "winter maintenance services".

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

- **Amendments.** A notice can appear multiple times under one reference number with different
  amendment numbers. Aggregates deduplicate to the latest amendment; totals will not match a naive
  sum over the raw CSV, and the reconciliation test asserts the intended behaviour rather than the
  naive one.
- **Mixed currencies.** `contractCurrency` is not always CAD. Aggregates do not convert between
  currencies and report per-currency totals instead.

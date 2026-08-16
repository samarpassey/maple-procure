# Known limitations

Everything here is true of the code as it stands. Anything fixed moves out of this file in the
same commit as the fix.

**Status: components 0–5 of 8 complete.** Ingest, the query layer, four read tools, both
transports, scoped bearer auth and structured logging work. There is no `export_report`, so the
server cannot write anything, and nothing is deployed.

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
  authorization server, no token rotation, no expiry and no per-user identity. Tokens are read
  from an environment variable at startup, so revoking one is a restart. The SDK's OAuth
  resource-server path is deliberately unused: it would advertise
  `/.well-known/oauth-protected-resource` naming an authorization server that does not exist.
- **Tokens are compared against a plaintext list.** They are not hashed at rest, so anyone who
  can read the process environment holds every credential. Comparison is constant-time, so the
  tokens themselves are not guessable by timing, but that is the only thing that protects them.
- **Over stdio there are no tokens at all.** Scopes come from `MAPLE_PROCURE_SCOPES` on the
  server process and apply to everyone talking to it — it authorises the process, not a caller.
  There is no transport there that could carry a credential.
- **Nothing is deployed.** The HTTP server has only ever run locally.
- **No rate limiting**, and no request size limit beyond the SDK's default.
- **DNS-rebinding protection is only automatic for localhost.** A deployed instance must set
  `MAPLE_PROCURE_HOST` to its public hostname; unset, it accepts any `Host` header.
- **Not threat-modelled against a hostile user.** No adversarial testing has been done.

## Human-in-the-loop

- **`export_report` is not built.** Nothing this server exposes can write. The two paths below
  describe the design in `PLAN.md` §6, not code that exists.
- **MRTR will require client support.** On clients that do not implement Multi Round-Trip
  Requests, `export_report` is to fall back to the two-call confirm-handle flow. The write is
  gated either way, but the in-client prompt only appears on clients that support it.

## Observability

- **Logs go to stderr and nowhere else.** There is no shipping, no rotation and no retention
  policy; whatever runs the process owns the output.
- **Traces need an exporter that is not configured here.** Spans are emitted by the SDK on every
  message and are a no-op until an OpenTelemetry SDK and exporter are installed, so `trace_id`
  is absent from log lines by default.
- **Only tool calls are logged.** `tools/list`, discovery and pings leave no line, so the logs
  are not a complete request record and cannot be used to measure total traffic.
- **Argument values are redacted, which cuts both ways.** A search that returned nothing cannot
  be reproduced from the logs — only its length is recorded. That is the intended trade.
- **No metrics and no alerting.** Durations are in the log lines, but nothing aggregates them.

## Tool behaviour

- **The coverage notes are advisory.** Every result states its own gaps in `notes`, and the
  descriptions tell the model to repeat them. Nothing enforces that it does. A model can still
  present a partial spend total as complete; the payload will contradict it, but only if
  someone reads the payload.
- **Cache directives are invisible to current clients.** `tools/list` and `server/discover`
  carry `ttlMs` and `cacheScope`, but only on a `2026-07-28` connection. Claude Desktop and
  Claude Code negotiate `2025-11-25`, where the SDK strips both fields.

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

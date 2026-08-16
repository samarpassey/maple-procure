# Known limitations

Everything here is true of the code as it stands. Anything fixed moves out of this file in the
same commit as the fix.

**Status: components 0–7 of 8 complete.** Ingest, the query layer, all five tools, both
transports, scoped bearer auth, structured logging and the confirmed-write flow all work, and
the HTTP transport is deployed on Render. There is no demo recording yet.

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
- **The deployed instance is a free-tier demo, not production.** It spins down when idle, and
  because the disk is ephemeral it re-ingests from CanadaBuys on every cold start — so a boot
  depends on CanadaBuys being reachable, and its WAF returns transient 403s to repeated bulk
  downloads. A single instance, no redundancy, and its published token is deliberately
  read-only.
- **No rate limiting**, and no request size limit beyond the SDK's default.
- **DNS-rebinding protection is only automatic for localhost.** A deployed instance must set
  `MAPLE_PROCURE_HOST` to its public hostname; unset, it accepts any `Host` header.
- **Not threat-modelled against a hostile user.** No adversarial testing has been done.

## Human-in-the-loop

- **MRTR requires client support.** On clients that do not implement Multi Round-Trip Requests,
  `export_report` falls back to the two-call confirm-handle flow. The write is gated either way,
  but the in-client prompt only appears where the client declares form elicitation — which
  today's Claude Desktop and Claude Code do not, since they negotiate `2025-11-25`.
- **The confirmation gate is a gate, not proof of consent.** It guarantees two calls with a
  server-minted handle in between. It cannot guarantee a *human* saw the preview: on the
  handle path, a model that decides to pass the handle straight back has satisfied it. That is
  why the preview text tells the model to ask first, and why the elicitation path exists for
  clients that can show a real prompt.

  **Confirmed in live testing, 2026-08-16** — first session against Claude Desktop over stdio.
  Two export requests in one session produced two different behaviours:

  - *Ambiguity present.* Asked for "the three tenders closing this week", the model got a
    preview listing four, stopped, and asked which set was wanted before confirming. The
    description's "first call never writes; ask the human" instruction did its job. 103 seconds
    elapsed between preview and confirmation.
  - *Instruction explicit.* Told "export it again", the model ran a fresh preview and passed the
    new handle straight back to itself in the same turn, writing a second file without showing
    anyone the new preview. 11 seconds between the two calls. Defensible given the instruction,
    and an exact demonstration of the limitation: **on the handle path the checkpoint is a norm
    the model observes under ambiguity, not a wall it cannot cross.** Human-in-the-loop is
    enforced by description wording plus model judgement, not by mechanism.

  The server log settles what the model actually did on that second turn: it went **straight to
  a fresh preview**. It never re-sent the spent handle, so no `-32004` was ever raised — the
  model had already stated the old handle was spent, and acted on that rather than testing it.

  What held regardless, so the limitation is not overread:

  - **Single use held.** The spent handle was never reused; a full fresh cycle was required and
    run.
  - **Content binding is visible in the output.** Both files are named
    `maple-report-<timestamp>-94c76a42.md` and both hash to `94c76a42e82d…` — byte-identical
    documents with identical digests across two independent approval cycles. The filename
    suffix is the first eight hex of the content hash, so anyone can check this.
  - **PII discipline held across tools.** Neither export contains an `@` at all, and earlier in
    the same session `get_tender(include_contact=true)` was refused `-32002` twice before the
    `pii` scope was granted.

  **What would actually fix it:** the confirmation has to terminate at the human rather than at
  the model — client-side elicitation (the MRTR path, already built and tested) or a client
  whose UI surfaces the preview as a user-facing approval step. Until clients support that, the
  handle path's guarantee is precisely *what gets written is exactly what was previewed*
  (content-bound, single-use, tamper-evident) — **not** *a human read the preview*.
- **Spent handles are remembered in memory, per process.** Single use holds within one running
  server. Two instances sharing `MAPLE_PROCURE_CONFIRM_KEYS` would each accept the same handle
  once, so a replay across instances could write twice. Sound for the single-instance deploy
  this targets; a multi-instance one needs shared storage.
- **Handles do not survive a restart unless keys are configured.** With `MAPLE_PROCURE_CONFIRM_KEYS`
  unset the key is generated at startup, so a restart invalidates every outstanding handle. The
  failure is safe — the export is refused, not mis-written — but it looks like a bug.
- **Exports accumulate.** Files are written under `exports/` and nothing deletes them. There is
  no quota, and on an ephemeral disk they vanish with the instance.
- **A report is written on the server, not delivered.** There is no download endpoint; the tool
  returns a path. On a deployed instance that path is not reachable by the user at all.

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
- **5% of tenders and 64% of awards have no notice link.** Canonical URLs are built from the
  reference number and resolve for `MX-`, `cb-` and `WS` prefixes. Other prefixes 404 on the
  modern site, so those rows carry `notice_url` null rather than a broken link. For tenders that
  is 47 of 937 rows, almost all legacy `SSC-` and `PW-` references. For awards it is 1,773 of
  2,755 — 1,633 of them a single `CW2` prefix — so *most* award rows cannot be linked at all and
  must be cited by reference number. The tool descriptions say so rather than promising a link
  on every row; a model that constructs a URL from a reference number will produce a 404.
- **Region filters miss 126 open tenders** whose `regionsOfDelivery` is blank in the source. The
  filter excludes them and reports the count as `region_unspecified_excluded`, so the gap is
  visible in the result — but a region search still cannot tell you whether any of those 126 are
  relevant to it.
- **Closing times have no timezone.** The source publishes `2029-03-31T13:00:00` with no offset,
  so times are stored exactly as given and should not be compared across zones.
- **Amendments are separate notices.** Each amendment has its own reference number and is tagged
  `Original` / `Amendment` / `Termination`. Counting notices is not the same as counting
  contracts, and the tools count notices.

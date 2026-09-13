# Decisions

Newest last. One entry per decision that would otherwise look arbitrary later.

---

### 2026-08-15 — Data source: CanadaBuys, not Ontario or provincial portals

Federal CanadaBuys publishes bulk CSV under the Open Government Licence with a documented refresh
cadence and a stable schema. Provincial portals are inconsistent, several require scraping, and
licensing varies. Federal-only is a real limitation and is disclosed in `KNOWN_LIMITATIONS.md`
rather than hidden.

### 2026-08-15 — Scope: open tenders + FY2026-27 awards only

~16 MB total, versus 97 MB for the full award history since 2022. The full file makes ingest slow
and the repo unfriendly to clone-and-run, for questions that are mostly about current activity.
Adding earlier fiscal years is a one-line change to the source list if it's ever wanted.

### 2026-08-15 — Contact details excluded from default tool output

The tender file carries `contactInfoName`, `contactInfoEmail` and `contactInfoPhone` in the clear.
Publishing it is legal under the OGL, so this is not a compliance requirement — it is a deliberate
minimisation choice, for three reasons:

1. A token-authenticated endpoint returning hundreds of contacts per call is a different
   disclosure from a public webpage showing one. Aggregation changes the nature of the release.
2. Contacts flowing through tool results would also land in structured logs and exported report
   files on a deployed host — creating a PII-in-logs problem for no benefit.
3. They are 8 of 67 columns, high-cardinality and near-zero signal for the questions the tools
   answer. Filtering by default with opt-in expansion is the recommended shape for tool responses.

Implementation: contacts land in a separate `tender_contacts` table, returned only under the
`pii` scope and only when a caller explicitly asks.

### 2026-08-15 — Static scoped bearer tokens instead of OAuth 2.1

The spec's authorization model is OAuth 2.1 resource-server. Standing up an authorization server
is out of proportion to this project. Static tokens carrying `read` / `pii` / `export` scopes give
a real, testable auth boundary. Stated as a stand-in in the README; never described as
OAuth-compliant.

### 2026-08-15 — `export_report` uses a confirm-handle first, MRTR second

MRTR requires client support, and the human-in-the-loop behaviour is the most important thing the
project demonstrates. The confirm-handle path — server-minted handle passed as an ordinary tool
argument — works on every client and is the spec's own prescribed replacement for sessions. MRTR
is layered on top for clients that support it, not depended upon.

### 2026-08-16 — Target spec `2026-07-28` on `mcp==2.0.0` stable

Considered pinning to the 1.x line for ecosystem familiarity. Rejected: 2.0.0 went stable the same
day as the spec, a v2 server still answers the legacy `initialize` handshake so older clients keep
working, and the SDK ships `OpenTelemetryMiddleware` and an encrypted `request_state` codec that
components 5 and 6 would otherwise hand-roll.

### 2026-08-16 — Fields are declared once, in `mapping.py`

The first draft of ingest had three near-identical functions building per-table dicts, with the
field names repeated again in the DDL and a third time in the INSERT column order — about 120
lines of duplication and three places to forget a field. Replaced with one `Field` spec per
column; the DDL, the INSERT, and the row builder all derive from those tuples. A field can no
longer be added to one and missed in another, and `ingest.py` dropped from 333 to ~230 lines.

A 250-line cap on Python files is enforced by `tests/test_file_sizes.py`. Raising it is allowed,
but only as a deliberate diff someone has to review.

### 2026-08-16 — `award_value` is a derived column, and never zero

Two amount fields exist and both are mostly zero: `contractAmount` is 0 in 1,496 of 2,751 rows,
`totalContractValue` in 866. Zero means "not disclosed", not "free". Ingest derives a single
`award_value` — `totalContractValue` when positive, else `contractAmount`, else NULL — so
aggregates have one honest field. Rows with no usable figure are excluded from totals rather
than summed as zero, which would understate spend without saying so. 1,941 of 2,751 rows
(70.6%) end up with a value; the rest are counted but not valued.

### 2026-08-16 — Notice URLs are constructed, and NULL when they won't resolve

Awards have no URL column, and 520 of 936 tenders have an empty `noticeURL` — where present it
usually points at Ariba or MERX rather than CanadaBuys. Since every tool result is supposed to
cite a government source, ingest builds the canonical `canadabuys.canada.ca` notice URL from the
reference number. It resolves for `MX-`, `cb-` and `WS` prefixes (889 of 936) and 404s for
legacy `PW-` and `SSC-` ones, so those get NULL. Emitting a link that breaks would be worse than
emitting none. The publisher's own URL is preserved separately as `external_url`.

### 2026-08-16 — Schema drift fails on removal, warns on addition

A missing or renamed required column raises and aborts the load. A column we don't read is
recorded on the ingest run and printed, but does not fail. Removals are the failure that would
quietly fill a column with nulls and go unnoticed; additions are routine publisher behaviour and
should not take the server down. Both files currently carry unread columns — 39 and 50 — almost
all of them the French duplicates.

### 2026-08-16 — `data/` and `*.sqlite` are gitignored

A committed database is a snapshot that silently goes stale and gets trusted. The repo ships the
ingest script and a small fixture; a clean clone reproduces with
`make install && make ingest && make test`.

### 2026-08-16 — A region filter excludes blank-region tenders, and reports how many

126 of 936 open tenders leave `regionsOfDelivery` blank. Three options: exclude them, include
them in every region, or add a flag. Including them makes a filter return rows that do not match
it — a search for Ontario work would surface notices that could be anywhere. A flag puts the
question to the model on every call, against the one-clear-purpose rule in `.claude/rules/tools.md`.

So a region filter means what it says, and the gap is disclosed instead of hidden: the result's
`coverage` block carries `region_unspecified_excluded`, verified at 126 against the live data.
Every result already had to explain itself; this is the same principle applied to a filter.

### 2026-08-16 — `summarize_spend` totals one currency per call

The awards file holds 2,527 CAD, 178 blank, 42 USD and 4 EUR, and no conversion is performed.
Putting currency in the group key was rejected: a `top_n` ranking would then have a USD row and a
CAD row competing for the same slot, which is exactly the comparison the data does not support.
Hard-coding CAD was rejected too — it covers 92% of rows but makes the other 224 permanently
unreachable.

Instead: one currency per call, `CAD` by default, `"unspecified"` for the rows that name none.
Every result carries `rows_by_currency` for the whole period, so a caller can always see what the
total left out and ask again. Alongside it, `valued_rows` and `unvalued_rows` say how many rows
the total is actually built from — 1,895 of 2,527 CAD rows at the time of writing. A spend figure
from this tool is a floor, and says so in the same payload.

### 2026-08-16 — FTS5 query text is rebuilt from word tokens, not passed through

Parameterised SQL protects the *statement*; it does not protect the FTS5 `MATCH` expression,
which is a query language of its own. A user's stray `"` is a syntax error and a bare `NEAR` is
an operator, so binding the raw string either raises or silently runs a different search than the
one asked for. `db.fts_query` extracts word characters, quotes each token as an FTS string
literal, and ANDs them.

Input with no word characters at all raises rather than returning an unfiltered query — the
failure mode to avoid is a junk search quietly matching every row and looking like a real answer.

### 2026-08-16 — The query layer is read-only, and splits by table

`db.open_db` opens SQLite with `mode=ro`, so the query layer is structurally incapable of
writing even if a bug tried; `export_report` (component 6) is the only writer and will hold its
own connection. `Result` cannot be constructed without a `Provenance`, and `provenance()` raises
`MissingProvenanceError` rather than emitting a blank `as_of` that a reader would take on trust.

The queries live in `tenders.py` and `awards.py` rather than one `queries.py`, which hit 278
lines — over the cap, and the cap is a signal to split. Shared primitives (connection, `Result`,
`Where`, the escapers) stay in `db.py`.

### 2026-08-16 — Every result states its limits in sentences, not only in fields

The query layer already reported each gap as a number: `unvalued_rows`,
`region_unspecified_excluded`, `rows_by_currency`, `withheld`. Shipping only those was
tempting — the data is all there, and prose in a payload feels like the model's job.

It does not work. A model given twenty rows of contracts and `{"unvalued_rows": 810}` will
summarise the twenty. The number reads as metadata; it gets used for arithmetic if at all, not
repeated to the user. So every result also carries a `notes` list of plain statements — "These
totals are a floor, not a complete figure… Say this when reporting a total" — built in
`tools/notes.py`. The numbers stay in `coverage` for anything that wants to compute with them.

The cost is tokens on every call, and notes that are wrong are worse than none: the truncation
note names the argument that would show more rows, because telling a model to raise `limit` on
`summarize_spend`, which caps with `top_n`, sends it somewhere that does not exist.

### 2026-08-16 — Scopes resolve through a context variable, before there is any auth

Component 4 brings bearer tokens; the `pii` gate is needed now. Rather than stub it, `scopes.py`
resolves the caller's scopes from a `ContextVar` and falls back to `MAPLE_PROCURE_SCOPES`,
defaulting to `read` alone. Over stdio there is no transport that could carry a token, so the
environment is the only honest source — and the default means personal data is off unless a
human deliberately turned it on.

Handlers call `scopes.require("pii")` and never learn where the answer came from, so component 4
replaces the source without touching them. Verified that contextvars propagate into the worker
threads the SDK runs sync tool handlers in, which is what makes this work at all.

An unknown scope name raises instead of being dropped, and `server.main` validates at startup —
a typo'd `MAPLE_PROCURE_SCOPES` should fail while the operator is still watching, not hours
later as a permission error with no visible cause.

### 2026-08-16 — Component 3 ships four tools, not the five in the plan

`PLAN.md` lists `export_report` in the component 3 tool table with its behaviour deferred to
§6, where it is built once and properly. Building it now would mean building it twice, and a
placeholder that appears in `tools/list` without working would break the standing rule against
publishing a capability that is not in the code. `TOOL_ORDER` in `tools/__init__.py` is where it
joins, and the schema snapshot will show the addition as a reviewable diff.

### 2026-08-16 — Tool errors are mapped in one place, and only for what a caller can fix

`tools/errors.py` maps three exception classes to codes in the implementation-defined range:
`ScopeError` → `-32002`, missing database → `-32003`, `ValueError` → `-32001`. Each carries a
`remedy` string, because the reader is usually a model deciding what to tell a user, and
"forbidden" alone does not distinguish *fix your arguments* from *stop retrying*.

Deliberately nothing else is mapped. An unexpected exception stays unmapped and surfaces as a
tool execution failure — dressing a bug up as a clean protocol error would hide it. For the
same reason `sqlite3.OperationalError` is *not* mapped to "no data": it is as likely to be a
malformed query as a missing table.

### 2026-08-16 — Deploy to Render, and rebuild the database at boot

The alternative to deploying is a demo nobody can touch: the auth boundary is the most
interesting thing here, and "there is a 401 on the other side of this token" is worth more as a
URL than as a passing test. Fly was the other candidate and lost on setup cost — a Dockerfile and
volume configuration to solve a problem this project does not have.

Render's disk is ephemeral and the free tier sleeps, so `data/maple.sqlite` does not survive a
cold start. That is fine here and does not need a volume: ingest takes about six seconds on ~16 MB,
so the start command runs it and the database is rebuilt from the publisher's current files. A
cold start therefore yields *fresher* data than a persisted disk would, and `as_of` reports it
either way. The cost is a slow first request after a sleep, and a hard dependency on CanadaBuys
being reachable at boot.

Consequences for component 4: bind the port from `$PORT` rather than hard-coding 8000, and keep
`/healthz` cheap enough to answer before ingest finishes — a health check that opens the database
would fail the deploy on every cold start.

This is a container on a PaaS. It is **not** AWS or Azure and must never be described as cloud
experience.

### 2026-08-16 — The SDK's OAuth resource-server path is not used

`MCPServer` will wire up `AuthenticationMiddleware` and `RequireAuthMiddleware` for a custom
`TokenVerifier`, which was tempting — it is the SDK's own machinery and it produces
standards-shaped 401s. But that path only activates with `AuthSettings`, which requires an
`issuer_url` and mounts `/.well-known/oauth-protected-resource` advertising an authorization
server. We do not run one. Publishing metadata pointing at a fiction is precisely the
"never claim a capability that isn't in the code" rule, applied to a well-known URI.

So `app.py` carries about thirty lines of ASGI middleware instead. It still emits RFC 6750
`WWW-Authenticate` challenges — standards-shaped where that is honest, silent where it is not.

### 2026-08-16 — Two layers of refusal: HTTP for the endpoint, JSON-RPC for the tool

A single mechanism would have been simpler. It is the wrong shape, because the two refusals
answer different questions.

*May you talk to this server at all* is transport-level, and is answered before the MCP
machinery runs: no header is `401 invalid_request`, an unrecognised token is `401
invalid_token`, and a token lacking the baseline `read` scope is `403 insufficient_scope`. The
401/403 split is the point — one says re-authenticate, the other says do not bother, and
collapsing them sends a client into a retry loop that cannot succeed.

*May you do this particular thing* is answered inside the protocol, as `-32002` in a `200`.
`pii` and `export` are checked in the tool handlers, so the refusal reaches the model as a
readable error carrying a remedy. A transport 403 mid-conversation is something a model can only
report as a failure; a tool error is something it can explain to a user.

`read` as the baseline is what makes both layers meaningful at once: a token can be turned off
at the door without being deleted.

### 2026-08-16 — Streamable HTTP is stateless, and the MCP app is mounted at the root

`stateless_http=True` follows the spec — there are no protocol sessions and no `Mcp-Session-Id`
— and it has an auth consequence worth naming: a token's scopes cannot outlive the request that
presented them, because there is no session for them to attach to. Scopes are published in a
`ContextVar` by the middleware and read by the tool handlers; verified that the value survives
both the task the streamable-HTTP manager spawns per request and the worker thread the SDK runs
sync handlers in.

The MCP app owns the full `/mcp` path and is mounted at `/`, rather than owning `/` and being
mounted at `/mcp`. The second reads better and was the first attempt; it makes Starlette answer
`POST /mcp` with a 307 to `/mcp/`, and a redirected POST is exactly what an MCP client will not
follow. Health routes are registered before the mount, so they match first and stay outside the
token check.

### 2026-08-16 — Argument values are redacted by default, by name not by type

The log line records the *shape* of a tool call's arguments, not its values: `keywords` becomes
`"str(36)"`, never the words. The obvious alternative — log strings but not other types — was
rejected because it gets the default backwards.

A log is the easiest place for personal data to accumulate unnoticed. It is written on every
call, kept longer than anything else, and read by more people than the database. This dataset
makes it worse: tender descriptions carry inline emails and phone numbers, so users type them
into searches, and a search term is therefore PII-shaped input.

So `LOGGABLE_ARGUMENTS` is an allowlist of names whose domain is closed — `limit`, `group_by`,
`currency`, `include_contact`, the dates. Anything not on it is redacted, which means a tool
added later is safe before anyone thinks about it. `tests/test_observability.py` asserts no
free-text name is ever on the list, and that every argument of every tool is deliberately one or
the other.

`include_contact` is on the allowlist on purpose. It is a bool, so it discloses nothing, and it
is the single field a reviewer asking "who pulled contact details" needs.

Rejected credentials are never logged either. Someone mistyping a hostname sends a *valid* token
to the wrong server, and logging what was presented is how a log becomes a place secrets end up.

### 2026-08-16 — Only tool calls are logged, and the log line carries the trace id

`tools/list` and `server/discover` are cacheable reference traffic; a line each would bury the
one anyone is looking for. Tool calls get a line whatever the outcome, including refusals —
the auth event you most want afterwards is the one that failed.

Transport-level refusals never reach the tool middleware, since they are rejected before the MCP
machinery runs, so `BearerAuth` logs those itself as `event: "auth"`. Without that, a 401 or 403
would leave no trace at all.

The line carries `trace_id` when an OpenTelemetry exporter is configured, which is what joins a
log to its span. That works because the SDK's `OpenTelemetryMiddleware` is outermost by default,
so its span is already current when the line is written — being the *inner* middleware is a
feature here, not an accident of ordering.

### 2026-08-16 — A confirmation is bound to the rendered content, not to the arguments

The obvious binding is the arguments: same `tender_refs`, same `format`, same handle. The SDK's
`RequestStateBoundary` does exactly that for MRTR state, hashing method plus arguments.

This binds to the sha256 of the **rendered document** instead, which is strictly stronger: it
also invalidates a handle when the underlying data changed between the preview and the
confirmation. What a human approved is a document, not an argument list.

It has a consequence that shapes `exports.py`: rendering must be deterministic. A "generated at"
line inside the report would change the hash between the two calls and no export could ever be
confirmed. So the document carries `as_of` — the ingest time, which is what a procurement report
needs anyway — and the write time lives in the filename. CSV is written with an explicit `\n`
terminator for the same reason; the `csv` module's default `\r\n` is a platform-dependent hash.

### 2026-08-16 — Single use is ours; everything else about the handle is the SDK's

`AESGCMRequestStateCodec` makes a handle unforgeable and unreadable, and `RequestStateBoundary`
adds expiry, audience and request binding to MRTR state. None of that provides **single use**: a
sealed token is perfectly replayable unless something remembers it. So `ConfirmationStore` keeps
a set of spent nonces, and that is the only piece of state this project holds in memory.

It is redeemed *before* the write, not after. If the write then fails the handle is still spent
and the export must be re-confirmed — the safe direction, since the alternative risks writing
twice.

The set is per process. Fine for one instance with five-minute handles; a multi-instance
deployment would need shared storage, and `KNOWN_LIMITATIONS.md` says so rather than pretending
otherwise.

### 2026-08-16 — MRTR is the optional half, and is not a weaker gate

The confirm-handle path was built first and works on any client that can call a tool. MRTR is
layered on top: when a client declares form elicitation, round one returns an
`InputRequiredResult` so the confirmation is a real prompt rather than a model deciding to pass
a string back to itself.

`ctx.elicit()` was rejected. It uses the back-channel — a server-to-client request — which
stateless HTTP does not have (`can_send_request=False`), so it would raise on exactly the
transport this server deploys with. MRTR's whole point is that the client re-issues the request
instead.

Crucially the MRTR path redeems the same handle as the confirm path, so it inherits single use,
expiry and payload binding rather than reimplementing them. Anything short of an explicit
`accept` carrying `confirm: true` — decline, cancel, an empty body — writes nothing. Tested
through a real client session for each.

### 2026-08-16 — `/readyz` is a second endpoint, because liveness and readiness differ here

`/healthz` deliberately never opens the database: this deploy rebuilds it at boot, and a health
check that failed during that window would stop the platform ever marking the service healthy.
That is correct for a *platform* health check, and it stays `render.yaml`'s `healthCheckPath`.

The cost is a blind spot. The boot-time ingest depends on CanadaBuys being reachable, and its
WAF returns transient 403s to repeated bulk downloads, so the process can come up holding no
data at all. `/healthz` answers `ok` throughout that, while every tool call returns `-32003`.
External monitoring watching liveness alone would report green for the whole outage — the
failure would be visible to callers and invisible to the owner.

`/readyz` is the readiness half. It reads each source's ingest provenance and returns `503` with
a reason when a source is missing or recorded a run that loaded no rows. Unauthenticated for the
same reason `/healthz` is — a monitor arrives without a credential, and nothing it reports is
not already on every tool result. Sync rather than async, so the sqlite reads run in a
threadpool instead of on the event loop.

Both are needed. Collapsing them either breaks the cold start, if the platform check reads the
database, or restores the blind spot, if monitoring only ever sees liveness.
`test_healthz_and_readyz_disagree_when_the_data_is_missing` is that argument written as a test:
if it ever passes with the two agreeing, one of them has stopped earning its place.

### 2026-09-13 — Date arguments are validated, because an invalid one returned a wrong answer

`closing_before`, `since` and `until` reached SQL unvalidated. Dates are stored and compared as
text, so an unusable value did not fail — it filtered. `closing_date <= 'banana'` is true of
every row, `award_date >= 'banana'` is true of none, and `2026-02-30` is a day that never
existed but sorts perfectly well between its neighbours. Measured against the 50-row fixture:

| argument | value | before | after |
|---|---|---|---|
| `closing_before` | `banana` | all 50 rows | `-32001` |
| `closing_before` | `2026-13-45` | 36 rows | `-32001` |
| `since` | `banana` | 0 rows | `-32001` |
| `until` | `banana` | all 50 rows | `-32001` |

The `since` case was the worst of them: `summarize_spend(since="banana")` returned a $0 total
with `valued_rows: 0`, which reads as "this buyer spent nothing in that period". Every one of
these answers carried full provenance and a `notes` list, so nothing in the payload contradicted
it. The caveats this project puts on every result are about *coverage* — they cannot flag an
answer that is simply wrong.

`arguments.iso_date` now requires a real calendar `YYYY-MM-DD` and raises `ValueError`, which
`errors.py` already maps to `-32001` with "adjust the arguments and call again". No tool
description changed, because all three already promised `YYYY-MM-DD` — the code just did not
hold anyone to it, so the tool snapshot is untouched.

One deliberate narrowing: a full timestamp such as `2026-09-01T13:00:00` used to work on
`closing_before` and is now rejected. It was never documented and one format is easier to state
than two. `end_of_day` still widens a bare date to cover the whole day, unchanged.

### 2026-09-13 — A REST surface beside `/mcp`, because a pipeline cannot read a JSON-RPC error

The first non-model client is a workflow engine that polls on a schedule and routes on what
comes back. JSON-RPC does not serve it: a tool-level refusal is a `-32001` inside an HTTP `200`,
which a deterministic pipeline reads as success. Wrapping `/mcp` in a translation layer was the
alternative and is worse — it would put the vocabulary in two places and leave the translation
untested against the thing it translates.

`/v1/tenders/search` and `/v1/tenders/{reference_number}` call `tenders.py` directly, the same
module the tools call, and return the same envelope with the same `notes`. A slimmer response
was considered and rejected: the caveats matter *more* without a model reading them, because a
triage decision made from this data has to be explainable from the payload alone months later.

Statuses divide on the only question an automated caller asks — can retrying ever work?

- `401` no credential or an unknown one, `403` known but insufficient scope. The same split
  `/mcp` makes, through the same `auth.resolve`, so the two doors cannot drift.
- `422` the arguments cannot be served. Both FastAPI's signature validation and the query
  layer's own checks land here, rewritten into one body shape so reading the reason needs no
  branch.
- `503` the data is absent. The only retryable failure, and it is genuinely transient on this
  deploy, which re-ingests at boot. `/readyz` already says the same thing the same way.

Two deliberate differences from the tools:

**`include_contact` is refused with 403, not `-32002`.** The gate is identical —
`scopes.require(PII)`, the same call the tool makes — and only the shape of the refusal differs.
A model can read a `-32002` remedy and explain it to a user; a pipeline can only branch on a
status.

**`region` is not offered, and is refused rather than ignored.** The filter excludes every
notice stating no region — 126 of 936 live — and reports the count in `coverage` for a reader to
notice. A pipeline has no reader, so the filter would be an invisible retrieval hole. Silently
ignoring the parameter would be worse still: someone porting a call from the MCP surface would
pass `region`, get unfiltered results, and have no way to tell the filter never ran. So it is
accepted only to be rejected, with a message naming `regions_of_delivery` as the way to filter
on the rows instead.

The routes are registered before the root mount, for the same routing reason the health
endpoints are. Unlike those they are not unauthenticated: each carries a bearer dependency
calling `auth.resolve`, because `BearerAuth` is ASGI middleware wrapping only the MCP mount and
never sees a request that a FastAPI route matches first.

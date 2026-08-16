# maple-procure — build plan

An MCP server over Canada's public tender and award data (CanadaBuys, Open Government
Licence – Canada). Target: **~17h**, cut line at hour 12.

Verified 2026-08-15 against live sources, not from memory.

## Verified facts

| Thing | Value |
|---|---|
| Open tenders CSV | `https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv` — 6.6 MB, 67 bilingual cols, daily 07:00–08:30 ET |
| New tenders (delta) | `.../newTenderNotice-nouvelAvisAppelOffres.csv` — 26 KB, every 2h 06:15–22:15 ET |
| Awards FY2026-27 | `.../2026-2027-awardNotice-avisAttribution.csv` — 9.9 MB, 68 cols, daily |
| Awards, all history | `.../awardNoticeComplete-avisAttributionComplet.csv` — **97 MB**, daily |
| Licence | Open Government Licence – Canada (attribution required) |
| Spec | `2026-07-28` — stateless core, no `Mcp-Session-Id`, MRTR replaces elicitation/create, Logging deprecated |
| SDK | `mcp` **2.0.0 stable** (2026-07-28). Deps include `opentelemetry-api`, `starlette` |

Key columns — tenders: `referenceNumber`, `title-*-eng`, `tenderClosingDate`, `gsin`, `unspsc`,
`procurementCategory`, `regionsOfDelivery`, `contractingEntityName`, `noticeURL`,
`tenderDescription`, **`contactInfoName/Email/Phone`**.
Awards add: `supplierLegalName`, `contractAmount`, `totalContractValue`, `contractAwardDate`.

## Components, in build order

### 0 — Skeleton (0.5h)
`uv init`, pin `mcp==2.0.0`, pytest, ruff. `Makefile`: `ingest`, `test`, `serve-stdio`, `serve-http`.
MIT LICENSE + OGL attribution in README. `.gitignore` the DB and raw CSVs.

### 1 — Ingest (2.5h)
`ingest.py`: stream-download → validate → normalise → SQLite.
- **Schema-drift guard**: assert the expected column set; fail loudly, never silently.
- Drop `-fra` duplicates; keep English + language-neutral columns.
- Parse dates to ISO, amounts to numeric (they arrive as strings with junk).
- **PII policy at ingest**: contact columns land in a separate `tender_contacts` table, never
  joined into default tool output.
- Write an `ingest_runs` row: source URL, `Last-Modified`, sha256, row count, timestamp.
  This is the provenance source of truth.
- FTS5 virtual table over title + description.
- Ship `tests/fixtures/sample_tenders.csv` (~50 rows). Never commit the DB.

### 2 — Query layer (1.5h)
`db.py` — plain functions, parameterised SQL only, no ORM. Every function returns
`(rows, provenance)`. Tested independently of MCP.

### 3 — MCP server, stdio, 5 tools (3h)
`server.py`. Deterministic `tools/list` order; `ttlMs` + `cacheScope` on list results.

Shipped with **four** tools — `export_report` is built in §6 rather than twice. See
`docs/DECISIONS.md`.

| Tool | Args | Returns |
|---|---|---|
| `search_tenders` | keywords, category, region, closing_before, limit | ref, title, buyer, closing date, notice URL |
| `get_tender` | reference_number, include_contact=false | full record; contacts only when explicitly asked |
| `search_awards` | keywords / supplier, since, limit | supplier, amount, award date, buyer, notice URL |
| `summarize_spend` | group_by (buyer/supplier/category), period, top_n | aggregated totals + counts |
| `export_report` | tender_refs, format, confirm_handle | see §6 |

Every result carries `as_of`, `source_file`, `row_count`. Tool descriptions are prompt
engineering — write them for the model and record why in the README.

### 4 — HTTP + FastAPI + auth (2h)
FastAPI host app, streamable-HTTP MCP mounted under it. `/healthz`, `/version`.
Bearer token middleware; tokens carry scopes (`read`, `export`, `pii`). 401 vs 403 distinguished.
README states plainly that production would use the OAuth 2.1 resource-server flow — this is a
static-token stand-in, named as such.

### 5 — Observability (1.5h)
MCP Logging is deprecated in this spec; migration is stderr / OpenTelemetry.
- One structured JSON line per tool call: request id, tool, arg *shape* (values redacted),
  duration ms, rows returned, outcome, token subject.
- OTel span per tool call, reading `traceparent` from `_meta` per the new convention.

### 6 — export_report, human-in-the-loop (2h)
Two paths, fallback built first:
1. **Confirm-handle (always works).** First call returns a rendered preview plus a server-minted
   handle, and writes nothing. Second call with the handle executes. This is the spec's own
   replacement for sessions: server-minted handles passed as ordinary tool arguments.
2. **MRTR (when the client supports it).** Return `InputRequiredResult` with `inputRequests`;
   the client retries carrying `inputResponses`. Correlate via `requestState`.

Handles are single-use, expire in 5 min, and are bound to the exact payload hash — a changed
payload invalidates the confirmation.

### 7 — Tests (2.5h)
- **Schema drift** — mutated header fixture must fail ingest.
- **Auth boundary** — no token / wrong scope / expired; `pii` scope gates contacts; `export`
  scope gates writes.
- **Tool schemas** — snapshot test; schema changes are deliberate.
- **Reconciliation** — `summarize_spend` totals equal a direct count over the raw CSV fixture.
- **Confirmation** — export without a handle writes nothing; replayed handle rejected; mutated
  payload rejected.

### 8 — README + demo (2h)
60–90s recording at the top: Claude finding open tenders, pulling award history for a supplier,
then being *refused* an export until the human confirms. The refusal is the money shot.
Then: connector pattern, auth model, provenance, tool-description rationale, and
`KNOWN_LIMITATIONS.md` — federal only, refresh cadence, no attachment text, FTS not semantic,
static tokens.

## Cut line — at hour 12, in this order
1. OTel spans (keep JSON logs)
2. `summarize_spend`
3. MRTR path (keep confirm-handle)
4. Public deployment

**Never cut:** auth, provenance fields, the confirmation gate, the reconciliation test, the demo.

## Open decisions

None. Everything is settled, with the reasoning in `docs/DECISIONS.md`, which owns that state —
this section once listed three questions after two had been answered and implemented, because
the answers were recorded in one file and the questions left standing in another. Add a question
here only while it is genuinely open, and delete it when the entry lands in `DECISIONS.md`.

- **PII behind a `pii` scope** — yes (2026-08-15). Contacts live in `tender_contacts`, gated in
  the tool layer, off by default.
- **Data scope** — open tenders + FY2026-27 awards, not the 97 MB full history (2026-08-15).
- **Deployment** — Render, rebuilding the database at boot (2026-08-16).

## Standing rules for this repo
- Never publish a capability that isn't in the code today.
- A clean clone must reproduce: `make ingest && pytest`.
- Disclose gaps in `KNOWN_LIMITATIONS.md` rather than hiding them.

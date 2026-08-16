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

### 2026-08-16 — `data/` and `*.sqlite` are gitignored

A committed database is a snapshot that silently goes stale and gets trusted. The repo ships the
ingest script and a small fixture; a clean clone reproduces with
`make install && make ingest && make test`.

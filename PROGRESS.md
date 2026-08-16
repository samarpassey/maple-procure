# Progress

One line per component. Update in the same commit as the work.
Full scope for each is in `PLAN.md`.

| # | Component | Status | Notes |
|---|---|---|---|
| 0 | Skeleton — git, uv, deps, Makefile, licences, context files | ✅ done | `mcp==2.0.0` verified importable; API surface confirmed |
| 1 | Ingest → SQLite, schema-drift guard, PII split, provenance | ✅ done | 936 tenders + 2,751 awards load in ~6s; 39 tests |
| 2 | Query layer over SQLite | ⬜ next | |
| 3 | MCP server over stdio, 5 tools | ⬜ | |
| 4 | FastAPI host + streamable HTTP + scoped bearer auth | ⬜ | |
| 5 | Observability — JSON tool-call logs + OTel spans | ⬜ | SDK ships `OpenTelemetryMiddleware`; cheaper than planned |
| 6 | `export_report` — confirm-handle, then MRTR | ⬜ | SDK ships encrypted `request_state`; use it |
| 7 | Tests — drift, auth, schema snapshot, reconciliation, replay | ⬜ | |
| 8 | README + 60–90s demo recording | ⬜ | |
| — | Deploy (Render or Fly) | ⬜ | after 4 |

## Next step

Component 2, the query layer. Read `.claude/rules/tools.md` for the output contract every
query has to satisfy — `as_of`, `source_file`, `row_count` on everything, small default limits,
contacts only under the `pii` scope.

## Open threads

- **Award coverage is 70.6%.** 810 of 2,751 awards have no usable dollar figure, so
  `summarize_spend` must report how many rows it valued alongside every total, or it will look
  authoritative while being partial.
- **Region filtering misses 126 open tenders** with a blank `regionsOfDelivery`. Decide whether
  a region filter excludes them or includes them as "unspecified".
- Regenerating fixtures after a schema change is manual. Worth a `make fixtures` target if it
  happens twice.

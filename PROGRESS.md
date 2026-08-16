# Progress

One line per component. Update in the same commit as the work.
Full scope for each is in `PLAN.md`.

| # | Component | Status | Notes |
|---|---|---|---|
| 0 | Skeleton — git, uv, deps, Makefile, licences, context files | ✅ done | `mcp==2.0.0` verified importable; API surface confirmed |
| 1 | Ingest → SQLite, schema-drift guard, PII split, provenance | ⬜ next | |
| 2 | Query layer over SQLite | ⬜ | |
| 3 | MCP server over stdio, 5 tools | ⬜ | |
| 4 | FastAPI host + streamable HTTP + scoped bearer auth | ⬜ | |
| 5 | Observability — JSON tool-call logs + OTel spans | ⬜ | SDK ships `OpenTelemetryMiddleware`; cheaper than planned |
| 6 | `export_report` — confirm-handle, then MRTR | ⬜ | SDK ships encrypted `request_state`; use it |
| 7 | Tests — drift, auth, schema snapshot, reconciliation, replay | ⬜ | |
| 8 | README + 60–90s demo recording | ⬜ | |
| — | Deploy (Render or Fly) | ⬜ | after 4 |

## Next step

Component 1. Start by reading `docs/DATA.md` for the verified endpoints and column map.

## Open threads

- Nothing blocked.

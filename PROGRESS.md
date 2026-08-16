# Progress

One line per component. Update in the same commit as the work.
Full scope for each is in `PLAN.md`.

| # | Component | Status | Notes |
|---|---|---|---|
| 0 | Skeleton — git, uv, deps, Makefile, licences, context files | ✅ done | `mcp==2.0.0` verified importable; API surface confirmed |
| 1 | Ingest → SQLite, schema-drift guard, PII split, provenance | ✅ done | 936 tenders + 2,751 awards load in ~6s; 39 tests |
| 2 | Query layer over SQLite | ✅ done | `db.py` + `tenders.py` + `awards.py`; read-only conn; 100 tests |
| 3 | MCP server over stdio, 5 tools | ✅ done | 4 read tools; `export_report` is component 6. 155 tests |
| 4 | FastAPI host + streamable HTTP + scoped bearer auth | ✅ done | 401/403 split; stateless HTTP; 204 tests |
| 5 | Observability — JSON tool-call logs + OTel spans | ⬜ next | SDK ships `OpenTelemetryMiddleware`; cheaper than planned |
| 6 | `export_report` — confirm-handle, then MRTR | ⬜ | SDK ships encrypted `request_state`; use it |
| 7 | Tests — drift, auth, schema snapshot, reconciliation, replay | ⬜ | |
| 8 | README + 60–90s demo recording | ⬜ | |
| — | Deploy to Render, ingest at boot | ⬜ | after 4. See `docs/DECISIONS.md` |

## Next step

Component 5, observability. MCP logging is deprecated; the migration is stderr + OpenTelemetry
(`docs/SPEC-NOTES.md` §4). The SDK ships `OpenTelemetryMiddleware` and `extract_trace_context`,
so this is smaller than the 1.5h budget.

- **One JSON line per tool call** to stderr: request id, tool, argument *shape* with values
  redacted, duration, rows returned, outcome, and the token subject. `auth.Token.subject` exists
  for exactly this and is not a credential. Nothing that logs an argument *value* — free-text
  descriptions carry inline emails (`KNOWN_LIMITATIONS.md`), so values are how PII reaches logs.
- **An OTel span per tool call**, reading `traceparent` from `_meta`.
- Pass middleware via `MCPServer(middleware=...)`; `build_server` is where it goes, so stdio and
  HTTP both get it.

Then component 6 (`export_report`), which is the only remaining tool and the only writer. The
`export` scope is already parsed, carried on tokens and tested — it just gates nothing yet.

Note for the demo: `ttlMs`/`cacheScope` are only visible on a `2026-07-28` connection. Today's
Claude Desktop and Claude Code negotiate `2025-11-25` via the legacy `initialize`, where the SDK
strips them. See `docs/SPEC-NOTES.md` §5.

## Layer APIs

```python
from maple_procure import db, tenders, awards, scopes, server

conn = db.open_db()                     # read-only; raises DatabaseMissingError
tenders.search_tenders(conn, keywords=, category=, region=, closing_before=, limit=)
tenders.get_tender(conn, reference_number, *, include_contact=False)
awards.search_awards(conn, keywords=, supplier=, since=, until=, limit=)
awards.summarize_spend(conn, group_by=, currency=, since=, until=, top_n=)

with scopes.granted({"read", "pii"}):   # set per request by the HTTP layer
    ...                                 # scopes.require("pii") raises ScopeError
mcp = server.build_server(db_path)      # tools registered in TOOL_ORDER
app = app_module.create_app(db_path)    # FastAPI host; tokens from MAPLE_PROCURE_TOKENS
```

Queries return a `db.Result`. The tool layer sends `.as_dict()` plus `notes`: `rows`,
`row_count`, `total_matches`, `withheld`, `truncated`, `as_of`, `source_file`,
`source_last_modified`, `source_row_count`, `coverage`, `notes`. Default limit 20, hard cap 100.

Error codes: `-32001` invalid argument, `-32002` forbidden, `-32003` data unavailable.

## Open threads

- ~~Award coverage is 70.6%~~ — closed. Numbers in `coverage`, sentences in `notes`, and the
  floor stated in the `summarize_spend` description itself. Whether a model actually repeats it
  is a question for the component 8 demo, not something a test can settle.
- ~~Region filtering~~ — decided: the filter excludes blank-region tenders and reports
  `region_unspecified_excluded`. See `docs/DECISIONS.md`.
- **The `notes` wording is untested against a real model.** It is written to be repeated, but
  nothing yet proves a model repeats it. First honest signal is the demo recording.
- Regenerating fixtures after a schema change is manual. Worth a `make fixtures` target if it
  happens twice.
- The reconciliation figures in `tests/test_awards.py` are hard-coded from the fixture by hand.
  If `sample_awards.csv` is ever regenerated, they must be recomputed by hand too — recomputing
  them with the code under test would make the test assert only that the code agrees with itself.

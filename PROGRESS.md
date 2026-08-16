# Progress

One line per component. Update in the same commit as the work.
Full scope for each is in `PLAN.md`.

| # | Component | Status | Notes |
|---|---|---|---|
| 0 | Skeleton — git, uv, deps, Makefile, licences, context files | ✅ done | `mcp==2.0.0` verified importable; API surface confirmed |
| 1 | Ingest → SQLite, schema-drift guard, PII split, provenance | ✅ done | 936 tenders + 2,751 awards load in ~6s; 39 tests |
| 2 | Query layer over SQLite | ✅ done | `db.py` + `tenders.py` + `awards.py`; read-only conn; 100 tests |
| 3 | MCP server over stdio, 5 tools | ⬜ next | |
| 4 | FastAPI host + streamable HTTP + scoped bearer auth | ⬜ | |
| 5 | Observability — JSON tool-call logs + OTel spans | ⬜ | SDK ships `OpenTelemetryMiddleware`; cheaper than planned |
| 6 | `export_report` — confirm-handle, then MRTR | ⬜ | SDK ships encrypted `request_state`; use it |
| 7 | Tests — drift, auth, schema snapshot, reconciliation, replay | ⬜ | |
| 8 | README + 60–90s demo recording | ⬜ | |
| — | Deploy (Render or Fly) | ⬜ | after 4 |

## Next step

Component 3, the MCP server over stdio. The four query functions are done and tested; this step
wraps them in tool definitions and does **not** need new SQL. Read `docs/SPEC-NOTES.md` and
`.claude/rules/tools.md` first.

What the tool layer has to supply on top of the query layer:

- **Scope enforcement.** `tenders.get_tender(..., include_contact=True)` returns PII and
  deliberately does not check scopes — that check belongs in the tool handler, and the auth
  boundary tests in component 7 assert it.
- **Wording of the coverage block.** Queries return numbers (`unvalued_rows`,
  `region_unspecified_excluded`, `rows_by_currency`); the tool layer decides how they surface so
  a model states the gap rather than presenting a partial answer as a complete one.
- **Error mapping.** `fts_query` raises `ValueError` on unsearchable keywords and
  `summarize_spend` on a bad `group_by`; both need a JSON-RPC code in `-32000`–`-32019`.

## Query layer API

```python
from maple_procure import db, tenders, awards
conn = db.open_db()                     # read-only; raises DatabaseMissingError

tenders.search_tenders(conn, keywords=, category=, region=, closing_before=, limit=)
tenders.get_tender(conn, reference_number, *, include_contact=False)
awards.search_awards(conn, keywords=, supplier=, since=, until=, limit=)
awards.summarize_spend(conn, group_by=, currency=, since=, until=, top_n=)
```

Every one returns a `db.Result`. `.as_dict()` is the wire shape: `rows`, `row_count`,
`total_matches`, `withheld`, `truncated`, `as_of`, `source_file`, `source_last_modified`,
`source_row_count`, `coverage`. Default limit 20, hard cap 100.

## Open threads

- **Award coverage is 70.6%.** Resolved in the query layer: every award result reports
  `unvalued_rows`, and `summarize_spend` reports `valued_rows` beside every total. Still open for
  the tool layer — the descriptions must make a model *say* the total is a floor, not just have
  the number available.
- ~~Region filtering~~ — decided: the filter excludes blank-region tenders and reports
  `region_unspecified_excluded`. See `docs/DECISIONS.md`.
- Regenerating fixtures after a schema change is manual. Worth a `make fixtures` target if it
  happens twice.
- The reconciliation figures in `tests/test_awards.py` are hard-coded from the fixture by hand.
  If `sample_awards.csv` is ever regenerated, they must be recomputed by hand too — recomputing
  them with the code under test would make the test assert only that the code agrees with itself.

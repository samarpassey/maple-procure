# Progress

One line per component. Update in the same commit as the work.
Full scope for each is in `PLAN.md`.

| # | Component | Status | Notes |
|---|---|---|---|
| 0 | Skeleton — git, uv, deps, Makefile, licences, context files | ✅ done | `mcp==2.0.0` verified importable; API surface confirmed |
| 1 | Ingest → SQLite, schema-drift guard, PII split, provenance | ✅ done | 936 tenders + 2,751 awards load in ~6s; 39 tests |
| 2 | Query layer over SQLite | ✅ done | `db.py` + `tenders.py` + `awards.py`; read-only conn; 100 tests |
| 3 | MCP server over stdio, 5 tools | ✅ done | 4 read tools; `export_report` is component 6. 155 tests |
| 4 | FastAPI host + streamable HTTP + scoped bearer auth | ✅ done | 401/403 split; stateless HTTP; 204 tests. `/readyz` added 2026-08-16 — see `docs/DECISIONS.md` |
| 5 | Observability — JSON tool-call logs + OTel spans | ✅ done | Spans were free — the SDK installs them by default. 234 tests |
| 6 | `export_report` — confirm-handle, then MRTR | ✅ done | Both paths; 313 tests |
| 7 | Tests — drift, auth, schema snapshot, reconciliation, replay | 🟡 mostly | All five classes exist; see below |
| 8 | README + 60–90s demo recording | 🟡 mostly | README done, with a transcript verified against the deployed service. No recording yet |
| 9 | REST routes for pipeline clients — `/v1/tenders/*` | ✅ done | Two GET routes beside `/mcp`, same query layer, failures as HTTP statuses. 373 tests |
| — | Deploy to Render, ingest at boot | ✅ done | Live 2026-08-16. `MAPLE_PROCURE_CONFIRM_KEYS` deliberately unset — see `render.yaml` |

## Next step

Two things outstanding, in this order.

**The REST routes are not deployed or curled yet.** They pass 26 tests in-process against the
fixture database; nobody has hit them on the live instance. That is the next thing to do, and
the README section describing them is deliberately unwritten until it has happened —
invariant 5.

**The demo recording** — the last of component 8. The
README is written, and the session it quotes is real output from the deployed service, not an
illustration. All five tools work over both transports; what is left is showing it.

The demo script, from `PLAN.md` §8 — the refusal is the money shot:

1. Find open tenders (`search_tenders`), citing `notice_url`.
2. Pull a supplier's award history (`search_awards` / `summarize_spend`) and watch the model
   repeat the floor caveat from `notes`.
3. Ask for an export and get a **preview instead of a file**, then approve it.

Both questions the recording was once meant to settle were answered by the live session of
2026-08-16, so recording is now a matter of showing the behaviour rather than discovering it:
the `notes` bet held, and Claude Desktop takes the confirm-handle path because it negotiates
`2025-11-25`, so the elicitation prompt never appears. Both are written up under Open threads.

Component 7's five test classes all exist (drift, auth boundary, schema snapshot,
reconciliation, confirmation).

Note for the demo: `ttlMs`/`cacheScope` are only visible on a `2026-07-28` connection. Today's
Claude Desktop and Claude Code negotiate `2025-11-25` via the legacy `initialize`, where the SDK
strips them. See `docs/SPEC-NOTES.md` §5.

## Layer APIs

```python
from maple_procure import db, tenders, awards, scopes, server

conn = db.open_db()                     # read-only; raises DatabaseMissingError
tenders.search_tenders(conn, keywords=, category=, region=, closing_before=, limit=)
tenders.get_tender(conn, reference_number, *, include_contact=False)
tenders.get_tenders(conn, references)   # -> (Result, not-found refs); backs export_report
awards.search_awards(conn, keywords=, supplier=, since=, until=, limit=)
awards.summarize_spend(conn, group_by=, currency=, since=, until=, top_n=)

with scopes.granted({"read", "pii"}, subject="analyst"):   # set per request by the HTTP layer
    ...                                 # scopes.require("pii") raises ScopeError
store = confirm.ConfirmationStore()     # mint/redeem; single-use, 5 min, content-bound
mcp = server.build_server(db_path, store=store, export_dir=Path("exports"))
app = app_module.create_app(db_path)    # FastAPI host; tokens from MAPLE_PROCURE_TOKENS
```

Argument coercion and validation live in `arguments.py`, split out of `db.py` at the file-size
cap: `fts_query`, `like_contains`, `like_literal`, `category_code`, `end_of_day`, `clamp_limit`,
`iso_date`.

The REST surface is `rest.py`, registered by `create_app` before the MCP mount:

```
GET /v1/tenders/search       keywords, category, closing_before, limit
GET /v1/tenders/{reference}  include_contact   (pii scope)
```

Same query layer as the tools, same envelope including `notes`. It differs from `/mcp` in two
ways, both deliberate: failures are HTTP statuses rather than JSON-RPC codes (401 / 403 / 422 /
503, split so that only the 503 is worth retrying), and `region` is refused with 422 rather than
offered, because the filter silently drops notices that state no region and a pipeline has no
reader to notice the gap.

Queries return a `db.Result`. The tool layer sends `.as_dict()` plus `notes`: `rows`,
`row_count`, `total_matches`, `withheld`, `truncated`, `as_of`, `source_file`,
`source_last_modified`, `source_row_count`, `coverage`, `notes`. Default limit 20, hard cap 100.

Error codes: `-32001` invalid argument, `-32002` forbidden, `-32003` data unavailable,
`-32004` confirmation invalid (expired, spent, or bound to different content).

## Open threads

- ~~Award coverage is 70.6%~~ — closed. Numbers in `coverage`, sentences in `notes`, and the
  floor stated in the `summarize_spend` description itself.
- ~~Region filtering~~ — decided: the filter excludes blank-region tenders and reports
  `region_unspecified_excluded`. See `docs/DECISIONS.md`.
- ~~The `notes` wording is untested against a real model~~ — **tested and confirmed,
  2026-08-16**, first live session against Claude Desktop over stdio. The model relayed, in its
  own prose and unprompted, that spend totals were a floor rather than a total, that keyword
  coverage was limited, that the data was a snapshot and not a live feed, and that individual
  notices might be stale. This was the open bet of components 3 and 5 — sentences in the payload
  get repeated where numbers in a field do not — and it held. The wording stands as written.
- **The confirmation checkpoint did *not* hold unconditionally in the same session.** It held
  under ambiguity and was bypassed under an explicit instruction. Full account in
  `KNOWN_LIMITATIONS.md`; the short version is that the handle path enforces *what* is written,
  and only the MRTR path can enforce *who* approved it.
- Regenerating fixtures after a schema change is manual. Worth a `make fixtures` target if it
  happens twice.
- The reconciliation figures in `tests/test_awards.py` are hard-coded from the fixture by hand.
  If `sample_awards.csv` is ever regenerated, they must be recomputed by hand too — recomputing
  them with the code under test would make the test assert only that the code agrees with itself.

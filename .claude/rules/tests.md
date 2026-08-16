---
paths:
  - "tests/**"
---

# Test rules

Tests run against committed fixtures, never against the network. `make test` must pass on a clean
clone with no `make ingest` having been run.

## The five classes that matter

1. **Schema drift** — a fixture with a renamed or missing column must make ingest raise. The CSV
   is where untrusted input enters; that boundary gets the most tests.
2. **Auth boundary** — no token, bad token, and each scope: `read` cannot export, `read` cannot
   read contacts, `export` cannot bypass confirmation. Assert 401 and 403 are distinguished.
3. **Tool schema snapshot** — the serialised tool list is asserted against a checked-in snapshot,
   so a schema or description change is always a deliberate, reviewed diff.
4. **Reconciliation** — `summarize_spend` totals are asserted against an independent count over
   the raw fixture CSV, computed a different way than the production query. If the two agree only
   because they share a bug, this test is worthless — compute the expected value by hand in the
   fixture and hard-code it.
5. **Confirmation** — export without a handle writes nothing; a replayed handle is rejected; an
   expired handle is rejected; a handle bound to a different payload is rejected. Assert on the
   filesystem, not just the return value.

## Conventions

- Fixtures in `tests/fixtures/`, small and hand-checkable. `sample_tenders.csv` is ~50 real rows
  with contact fields replaced by obvious placeholders.
- No network calls, no sleeps, no ordering dependencies between tests.
- Prefer one assertion per behaviour with a name that states the behaviour.

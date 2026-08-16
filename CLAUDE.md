# MapleProcure

An MCP server over Canada's public tender and award data (CanadaBuys). Python, `mcp` 2.0.0,
SQLite, FastAPI host for streamable HTTP.

## Commands

| Command | What |
|---|---|
| `make install` | `uv sync --extra dev` |
| `make ingest` | Download CanadaBuys CSVs → build `data/maple.sqlite` |
| `make test` | pytest |
| `make lint` / `make fmt` | ruff check / ruff format+fix |
| `make serve-stdio` | MCP over stdio |
| `make serve-http` | FastAPI + streamable HTTP on :8000 |

## Invariants — do not break these without an entry in `docs/DECISIONS.md`

1. **Never commit data.** No CSVs, no `.sqlite`. A clean clone reproduces with
   `make install && make ingest && make test`. Only `tests/fixtures/*.csv` is committed.
2. **Parameterised SQL only.** No string interpolation into queries, ever.
3. **Every tool result carries provenance** — `as_of`, `source_file`, `row_count`. No exceptions.
4. **Contact details are off by default.** Buyer names, emails and phones live in
   `tender_contacts` and are returned only under the `pii` scope with an explicit argument.
5. **Never claim a capability that isn't in the code today** — in the README, the tool
   descriptions, or anywhere else. If it ships, it works; if it doesn't work, it's in
   `KNOWN_LIMITATIONS.md`.
6. **Docs change in the same commit as the code they describe.** A stale map is worse than no map.
7. **No Python file over 250 lines** — enforced by `tests/test_file_sizes.py`. When a module
   approaches the cap, that is the signal to split it, not to raise the cap. Declare a thing
   once: fields live in `mapping.py` and the DDL, INSERT, and row builders all derive from them.

## Read these when

| File | When |
|---|---|
| `PROGRESS.md` | **Start of every session.** Component states and next step. |
| `PLAN.md` | Before starting a component. Scope and the order scope gets dropped in. |
| `docs/DATA.md` | Touching ingest, columns, or anything about the source files. |
| `docs/SPEC-NOTES.md` | Touching the MCP server, transports, auth, or the export flow. |
| `docs/DECISIONS.md` | When a choice feels arbitrary — it probably was decided already. |
| `KNOWN_LIMITATIONS.md` | Before writing anything that claims what the server can do. |

Path-scoped detail lives in `.claude/rules/` and loads automatically when the matching files
are opened.

## Repo conventions

- Package is `src/maple_procure/`. Tests mirror it under `tests/`.
- Public-facing repo. Committed files describe the code and nothing else — no notes to self, no
  personal context, no third-party names.

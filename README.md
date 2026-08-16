# MapleProcure

An MCP server that gives Claude access to Canada's public procurement data.

Ask *"which IT tenders close in the next 30 days?"* or *"who has won snow-removal contracts in
Ontario, and for how much?"* and get an answer built from official CanadaBuys records, with a link
to the government notice behind every row.

> **Status: under construction.** Ingest and the query layer are in place; the tools, the server
> and auth are not implemented yet, so there is nothing to connect a client to.
> This README will not describe a capability until it exists in the code. Current state is in
> [`PROGRESS.md`](PROGRESS.md); accepted limitations are in
> [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md).

## What it will do

| Tool | Question it answers |
|---|---|
| `search_tenders` | What's open right now, by keyword, category, region, or closing date? |
| `get_tender` | Everything on one notice. |
| `search_awards` | Who won what, when, and for how much? |
| `summarize_spend` | Totals by buyer, supplier, category or period. |
| `export_report` | Draft a brief — **only after a human confirms the write**. |

Every result carries the source file it came from and when that file was last ingested, so an
answer can always be dated and traced back to the official notice.

## Quick start

```bash
make install      # dependencies into .venv
make ingest       # download CanadaBuys data, build data/maple.sqlite
make test
make serve-stdio  # or: make serve-http
```

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

No data is committed to this repository. A clean clone reproduces the database from the official
source with `make ingest`.

## Built on

- [`mcp`](https://pypi.org/project/mcp/) 2.0.0, targeting MCP spec revision
  [`2026-07-28`](https://modelcontextprotocol.io/specification/2026-07-28/changelog)
- SQLite with FTS5
- FastAPI, for the streamable-HTTP transport and its auth boundary

Both stdio and streamable HTTP are supported. Notes on what the `2026-07-28` revision changed,
and how those changes shaped this design, are in [`docs/SPEC-NOTES.md`](docs/SPEC-NOTES.md).

## Data

Tender and award notices published by Public Services and Procurement Canada via
[CanadaBuys](https://canadabuys.canada.ca/en/procurement-and-contracting-data), used under the
[Open Government Licence – Canada](https://open.canada.ca/en/open-government-licence-canada).

Contains information licensed under the Open Government Licence – Canada.

This project is not affiliated with or endorsed by the Government of Canada. Source files,
refresh cadence and the column map are documented in [`docs/DATA.md`](docs/DATA.md).

## Licence

MIT — see [LICENSE](LICENSE). The licence covers this software, not the government data it indexes.

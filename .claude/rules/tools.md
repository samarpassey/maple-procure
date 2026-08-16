---
paths:
  - "src/maple_procure/server*.py"
  - "src/maple_procure/tools/**"
  - "src/maple_procure/app.py"
---

# MCP tool rules

Read `docs/SPEC-NOTES.md` first — this SDK is `mcp==2.0.0` on spec `2026-07-28`, and several
things older tutorials show no longer exist (`FastMCP` is now `MCPServer`, elicitation is now
MRTR, MCP logging is deprecated).

## Tool descriptions are prompt engineering

The description and parameter names are the only thing the model sees when choosing a tool. Write
them for the model, not for a human reading source.

- One clear purpose per tool. If a human can't say which of two tools applies, the model can't.
- Say what the tool is **for** and, where they're confusable, what it is **not** for.
- Parameter names must be unambiguous on their own: `closing_before`, not `date`.
- Record *why* a description is worded the way it is when it was changed to fix a wrong tool
  choice. Those notes go in the README — they are the most interesting thing in the project.

## Output rules

- **Every result carries `as_of`, `source_file`, `row_count`.** No exceptions.
- **Always include `noticeURL`** so the model can cite a government source.
- **Default to a small `limit`** and truncate explicitly, saying how many rows were withheld.
  Context is finite; a tool that dumps 500 rows is a broken tool.
- **Never return contact fields** unless the caller holds the `pii` scope *and* passed the
  explicit argument.
- Return structured content, not prose. Let the model do the writing.

## Protocol rules

- `tools/list` returns tools in **deterministic order** and sets `ttlMs` and `cacheScope`.
- Cross-call state uses server-minted handles passed as ordinary tool arguments — the SDK's
  encrypted `request_state` codec, not a hand-rolled token. There are no protocol sessions.
- Errors use the implementation-defined range `-32000`–`-32019`; `-32020`+ is reserved for the
  spec.
- No MCP logging calls. Structured JSON to stderr, OTel spans via `OpenTelemetryMiddleware`.

## Writes

`export_report` is the only tool that writes. It must be impossible to make it write on a single
call, on any client, under any argument combination.

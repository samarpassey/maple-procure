# MCP `2026-07-28` — what changed and what it means here

We target spec revision **`2026-07-28`** on SDK **`mcp==2.0.0`** (stable, released 2026-07-28).
Verified against the installed package on 2026-08-15.

Older tutorials and most blog posts describe `2025-06-18` or `2025-11-25`. Several things they
show no longer exist. Read this before writing server code.

## Import map — things moved in 2.0.0

| You may expect | Actually |
|---|---|
| `mcp.server.fastmcp.FastMCP` | **`mcp.server.mcpserver.MCPServer`** |
| — | `mcp.server._otel.OpenTelemetryMiddleware`, `extract_trace_context` |
| — | `mcp.server.request_state` — `AESGCMRequestStateCodec`, `RequestStateSecurity` |
| — | `mcp.server.elicitation` — `elicit_with_validation`, `elicit_url`, `AcceptedElicitation`, `DeclinedElicitation`, `CancelledElicitation` |
| — | `mcp.server.auth.provider.TokenVerifier` — one method, `verify_token` |

`MCPServer` gives us `.tool()`, `.add_tool()`, `.middleware`, `.custom_route()`,
`.run_stdio_async()`, `.run_streamable_http_async()`, and `.streamable_http_app()` for mounting
under FastAPI. `token_verifier` is a constructor argument.

## Protocol changes that shape this build

**1. The protocol is stateless.** `initialize` / `notifications/initialized` are gone. Protocol
version and client capabilities ride in `_meta` on every request. Servers implement
`server/discover`. A v2 server still answers the legacy `initialize`, so older clients — including
today's Claude Desktop and Claude Code — keep connecting. That backward compatibility is what
makes the demo work.

The `_meta` envelope keys are namespaced, and all three are required on a 2026 request —
`io.modelcontextprotocol/protocolVersion`, `/clientInfo`, `/clientCapabilities` (constants in
`mcp_types`). Get the version key wrong and the request is routed as legacy, where
`server/discover` does not exist: the server answers `-32601 Method not found`, which reads
like a missing handler rather than a malformed envelope. Omit the other two and it is `-32602`.
Only relevant when hand-rolling JSON-RPC to poke at the server; `ClientSession` stamps them.

**2. `Mcp-Session-Id` and protocol-level sessions are removed.** The spec's stated replacement:
servers needing cross-call state use **explicit, server-minted handles passed as ordinary tool
arguments**. Our `export_report` confirm-handle is not a workaround — it is the prescribed
pattern. The SDK ships an encrypted, authenticated codec for exactly this
(`AESGCMRequestStateCodec`), so use it rather than rolling our own token.

**3. Elicitation is now Multi Round-Trip Requests (MRTR).** Server-initiated
`elicitation/create` is replaced by: the server returns an `InputRequiredResult`
(`resultType: "input_required"`) carrying `inputRequests`; the client **retries the original
request** with `inputResponses`. `notifications/elicitation/complete` and the `elicitationId`
field were removed — correlation across retries is done with `requestState`.

All results now carry a required `resultType` (`"complete"` or `"input_required"`).

**Implication for us:** MRTR requires client support. The confirm-handle path must work without
it, and must be built first, or the human-in-the-loop demo is hostage to the client.

**4. Logging is deprecated.** `logging/setLevel` is removed and the Logging feature is scheduled
for removal. The named migration is stderr (stdio) or **OpenTelemetry**. The spec documents OTel
trace-context propagation through `_meta` (`traceparent`, `tracestate`, `baggage`), and the SDK
depends on `opentelemetry-api` and ships `OpenTelemetryMiddleware`.

So observability here = structured JSON to stderr + OTel spans. Not MCP logging.

**Verified 2026-08-16.** `OpenTelemetryMiddleware` is installed by **default** on every
`MCPServer` — `Server.__init__` seeds `self.middleware` with one, ahead of anything passed to
the constructor. Adding your own produces two nested SERVER spans per message. It already reads
`traceparent` from `_meta` via `extract_trace_context` and is a no-op until an exporter is
configured, so the correct move is to add nothing and register only your own middleware.

Two more things about that middleware tier:

- It runs in `ServerRunner._on_request`, so **`MCPServer.call_tool()` bypasses it entirely**.
  Testing middleware means driving the real protocol, not the convenience API.
- `ServerRequestContext` (what middleware receives) is not `Context`: it has no `.headers`. Use
  `ctx.request`, which the transport sets to the HTTP request and leaves `None` on stdio.

Expect **two** SERVER spans per `tools/call` on a tool with string parameters: the SDK's
`_mcp_param_rejection` fetches the tool's input schema through an internal `tools/list` to apply
its resource-security checks. That is SDK-internal, not a duplicate request on the wire.

**5. List results are cacheable and ordered.** `tools/list`, `resources/list`, `prompts/list`
now require `ttlMs` and `cacheScope` (`"public"` | `"private"`) on results, and servers *should*
return tools in a **deterministic order** so clients can cache and so LLM prompt caches hit.

In the SDK: `MCPServer(cache_hints={"tools/list": CacheHint(ttl_ms=…, scope="public")})`. Keys
must be members of `CACHEABLE_METHODS` — `tools/list`, `prompts/list`, `resources/list`,
`resources/templates/list`, `resources/read`, `server/discover` — and a bad key raises at
construction. Hints only fill fields a handler left unset. Tool order is registration order.

**Verified 2026-08-16, and it matters for the demo:** `ttlMs`/`cacheScope` appear **only on a
`2026-07-28` connection**. A client that opens with the legacy `initialize` handshake
negotiates `2025-11-25`, and the SDK's per-version sieve strips both fields on the way out —
correctly, since they are 2026-era vocabulary. So the hints are real but invisible to today's
Claude Desktop and Claude Code. Tests must reach the modern wire with `session.discover()`;
`session.initialize()` silently tests the legacy path.

**6. Transport.** HTTP+SSE is deprecated — Streamable HTTP only. SSE stream resumability
(`Last-Event-ID`) was removed; a broken stream loses the in-flight request and the client
re-issues with a new request id. Standard `Mcp-Method` and `Mcp-Name` headers are required on
Streamable HTTP POSTs.

**7. Also deprecated:** Roots, Sampling, and OAuth 2.0 Dynamic Client Registration (in favour of
Client ID Metadata Documents). We use none of them. Twelve-month deprecation window, so they
still function — but new code should not adopt them.

**8. Error codes were repartitioned.** `-32000`–`-32019` implementation-defined,
`-32020`–`-32099` reserved for the spec. Resource-not-found moved from `-32002` to `-32602`.

## Auth position

The spec's full authorization story is OAuth 2.1 with the server as a resource server. This
project ships **static scoped bearer tokens** instead — enough to demonstrate a real auth
boundary and to make the `pii` and `export` scopes meaningful, without standing up an
authorization server. The README states this plainly as a stand-in. Do not describe it as
OAuth-compliant.

## Sources

- https://modelcontextprotocol.io/specification/2026-07-28/changelog
- https://blog.modelcontextprotocol.io/posts/2026-07-28/

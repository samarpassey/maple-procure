# Helper for the recorded demo. Sourced by demo.tape so the recording shows
# short, readable commands instead of a screenful of curl flags.
#
#   source demo/mcp.sh
#   mcp tools/list
#   mcp search_tenders '{"keywords":"software","limit":2}'
#
# Responses arrive as SSE, so `data: ` is stripped before the JSON reaches jq.
# For a tools/call the tool's own JSON payload is unwrapped from the MCP
# envelope; anything else is passed through as-is.

API=${API:-https://maple-procure.onrender.com}

# Supply a token in the environment: `TOKEN=... source demo/mcp.sh`. A read-only
# demo token for the deployed service is available on request (samarpartapp@gmail.com),
# or run your own instance and set MAPLE_PROCURE_TOKENS. See the README.
if [ -z "${TOKEN:-}" ]; then
  echo "demo/mcp.sh: set TOKEN before sourcing this file" >&2
fi

mcp() {
  local method=$1 body
  if [ "$method" = "tools/list" ]; then
    body=$(printf '{"jsonrpc":"2.0","id":1,"method":"tools/list"}')
  else
    body=$(printf '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"%s","arguments":%s}}' "$method" "${2:-\{\}}")
  fi

  curl -s -X POST "$API/mcp" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -H "Accept: application/json, text/event-stream" \
    -d "$body" \
  | sed -n 's/^data: //p' \
  | jq 'if .result.structuredContent then .result.structuredContent else . end'
}

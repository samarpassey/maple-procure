"""The Multi Round-Trip Request half of the confirmation flow.

Spec `2026-07-28` replaced server-initiated `elicitation/create` with MRTR: the server returns
an `InputRequiredResult` carrying `inputRequests`, and the client **retries the original
request** with `inputResponses` plus the echoed `requestState`. There is no back-channel call,
which matters here because stateless HTTP has no back-channel at all — `ctx.elicit()` would
raise `NoBackChannelError` on exactly the transport this server deploys with.

This is the *optional* half. It needs the client to declare form elicitation, so everything in
`export.py` still has to work when none of it applies. See `docs/DECISIONS.md`.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import Context
from mcp_types import ElicitRequest, ElicitRequestFormParams, InputRequiredResult

#: Key for the one question this server asks. Server-assigned, echoed back by the client.
CONFIRM_KEY = "confirm_export"


def from_context(ctx: Context | None, attribute: str) -> Any:
    """Read a `Context` property, treating "there is no request" as "nothing there".

    These properties raise `ValueError` outside a live request — which is what
    `MCPServer.call_tool` hands you. That is not an error here: no request means no client to
    put a question to, so the confirm-handle path is the right answer. The catch is narrow so a
    genuine fault inside the SDK stays visible.
    """
    if ctx is None:
        return None
    try:
        return getattr(ctx, attribute, None)
    except ValueError:
        return None


def supports_form_elicitation(ctx: Context | None) -> bool:
    """Whether this client can show the user a form. False means fall back to a handle."""
    capabilities = from_context(ctx, "client_capabilities")
    elicitation = getattr(capabilities, "elicitation", None)
    return getattr(elicitation, "form", None) is not None


def decision(ctx: Context | None) -> bool | None:
    """The user's answer: True to write, False to abandon, None if they were never asked.

    `decline` and `cancel` both mean no. Anything other than an explicit `accept` carrying
    `confirm: true` is a refusal — the default has to be "do not write".
    """
    answer = (from_context(ctx, "input_responses") or {}).get(CONFIRM_KEY)
    if answer is None:
        return None
    if getattr(answer, "action", None) != "accept":
        return False
    content = getattr(answer, "content", None) or {}
    return bool(content.get("confirm"))


def ask(*, message: str, request_state: str) -> InputRequiredResult:
    """Put the write to the user and hand back the state to echo on the retry.

    `request_state` is our own sealed handle. The SDK's `RequestStateBoundary` seals it again
    on the way out and unseals it on the retry, adding expiry, audience and request binding —
    but not single use, which is why the handle inside it is still ours to redeem.
    """
    return InputRequiredResult(
        input_requests={
            CONFIRM_KEY: ElicitRequest(
                params=ElicitRequestFormParams(
                    message=message,
                    requested_schema={
                        "type": "object",
                        "properties": {
                            "confirm": {
                                "type": "boolean",
                                "title": "Write the file",
                                "description": "Yes writes the report; no cancels it.",
                            }
                        },
                        "required": ["confirm"],
                    },
                )
            )
        },
        request_state=request_state,
    )

"""`export_report` — the only tool that writes, and the only one a human has to approve.

**It must be impossible to make this write on a single call, on any client, under any argument
combination** (`.claude/rules/tools.md`). The structure that guarantees it: the first call
renders, hashes and returns; the write sits behind a redeemed handle, and a handle only exists
because an earlier call minted one.

Two ways to get the second call. The fallback is built first, because MRTR needs client support
and the approval step is the point of the whole project:

1. **Confirm-handle.** The preview comes back with a handle; the caller repeats the request
   carrying it. Ordinary tool arguments, so this works on any client that can call a tool.
2. **MRTR** (`mrtr.py`). When the client declares form elicitation, round one returns an
   `InputRequiredResult`, so the confirmation is a real prompt rather than a model choosing to
   pass a string back.

Both redeem the same handle and inherit the same guarantees — see `confirm.py`.
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp_types import InputRequiredResult
from pydantic import Field

from .. import exports, scopes
from .. import tenders as queries
from ..confirm import ConfirmationError, ConfirmationStore
from ..db import Result
from . import mrtr
from .deps import OpenConnection
from .errors import as_mcp_errors
from .notes import envelope

#: An export is a document someone will read; hundreds of notices is a different artefact.
MAX_EXPORT_REFS = 50

EXPORT_REPORT = """\
Write a report of specific tender notices to a file on the server, as markdown or CSV.

**This tool never writes on the first call, by design.** Call it with `tender_refs` and it
returns a preview of the exact document plus a `confirm_handle`, having written nothing. To
actually write, call it again with identical arguments plus that handle — or answer the
confirmation prompt, on clients that show one. Tell the user what the preview contains and let
them decide; do not confirm on their behalf because the flow looks unfinished.

A handle lasts five minutes, works once, and is tied to the exact content previewed. If the
notices or the format change, the old handle stops matching and a fresh preview is needed.

Requires the `export` scope. Reports contain notice summaries and links only — never buyer
contact details, whatever scopes the caller holds."""


def register(
    server: MCPServer,
    open_connection: OpenConnection,
    store: ConfirmationStore,
    export_dir: Path,
) -> None:
    @server.tool(name="export_report", description=EXPORT_REPORT)
    @as_mcp_errors
    def export_report(
        tender_refs: Annotated[
            list[str],
            Field(
                description=(
                    "Exact reference numbers to include, as returned by search_tenders — for "
                    f"example ['MX-2026-12345']. Up to {MAX_EXPORT_REFS}. References with no "
                    "matching open notice are listed in the report as not found rather than "
                    "silently dropped."
                )
            ),
        ],
        format: Annotated[
            str,
            Field(
                default=exports.MARKDOWN,
                description="'markdown' for a readable brief, or 'csv' for a spreadsheet.",
            ),
        ] = exports.MARKDOWN,
        confirm_handle: Annotated[
            str | None,
            Field(
                default=None,
                description=(
                    "The handle from this tool's own preview response. Omit it to preview. "
                    "Only send one the user has approved: supplying it is what causes the "
                    "write. Never invent or guess a value."
                ),
            ),
        ] = None,
        ctx: Context | None = None,
    ) -> dict[str, Any] | InputRequiredResult:
        # Before any query and any file work: without `export` there is not even a preview.
        scopes.require(scopes.EXPORT)
        fmt = exports.normalise_format(format)
        references = _clean_references(tender_refs)

        with closing(open_connection()) as connection:
            result, missing = queries.get_tenders(connection, references)

        content = exports.render(result.rows, missing, result.provenance, fmt)
        digest = exports.content_hash(content)
        subject = scopes.subject()

        if confirm_handle is not None:
            store.redeem(confirm_handle, payload_hash=digest, subject=subject)
            return _written(result, missing, fmt, content, digest, export_dir, "confirm_handle")

        answer = mrtr.decision(ctx)
        if answer is not None:
            state = mrtr.from_context(ctx, "request_state")
            if state is None:
                raise ConfirmationError(
                    "an answer arrived without the state this server issued with the question"
                )
            store.redeem(state, payload_hash=digest, subject=subject)
            if not answer:
                return _declined(result, missing, fmt)
            return _written(result, missing, fmt, content, digest, export_dir, "elicitation")

        handle = store.mint(payload_hash=digest, subject=subject)
        if mrtr.supports_form_elicitation(ctx):
            return mrtr.ask(
                message=(
                    f"Write a {fmt} report of {result.row_count} tender notice(s) to a file on "
                    "the MapleProcure server? Nothing has been written yet."
                    + (f" {len(missing)} reference(s) were not found." if missing else "")
                ),
                request_state=handle,
            )
        return _preview(result, missing, fmt, content, handle, export_dir)


def _clean_references(tender_refs: list[str]) -> list[str]:
    """Strip, drop blanks, de-duplicate, keep order. Raises if nothing usable remains."""
    seen: dict[str, None] = {}
    for reference in tender_refs or []:
        cleaned = (reference or "").strip()
        if cleaned:
            seen.setdefault(cleaned, None)
    references = list(seen)
    if not references:
        raise ValueError("tender_refs must name at least one reference number")
    if len(references) > MAX_EXPORT_REFS:
        raise ValueError(
            f"tender_refs holds {len(references)} references; the limit is {MAX_EXPORT_REFS}"
        )
    return references


def _preview(
    result: Result, missing: list[str], fmt: str, content: str, handle: str, export_dir: Path
) -> dict[str, Any]:
    payload = envelope(
        result,
        "Nothing has been written. This is a preview of the exact document that would be "
        "created, and no file exists yet.",
        f"To write it, call export_report again with the same arguments plus "
        f"confirm_handle='{handle}'. Ask the user first — that second call is the approval "
        "step, and it is the only thing between a preview and a file.",
        "The confirmation expires in five minutes and can be used once. The file would be "
        f"written under {export_dir} on the server, not on the user's machine.",
    )
    payload["export"] = {
        "written": False,
        "format": fmt,
        "confirm_handle": handle,
        "not_found": missing,
        "preview": content,
    }
    return payload


def _written(
    result: Result,
    missing: list[str],
    fmt: str,
    content: str,
    digest: str,
    export_dir: Path,
    approved_by: str,
) -> dict[str, Any]:
    path = exports.write_report(export_dir, content, fmt, digest)
    payload = envelope(
        result,
        f"Written to {path} on the server — not on the user's machine, and not attached to "
        "this conversation. Say where it is.",
        "That confirmation is now spent. Exporting again needs a fresh preview.",
    )
    payload["export"] = {
        "written": True,
        "format": fmt,
        "path": str(path),
        "bytes": len(content.encode("utf-8")),
        "not_found": missing,
        "approved_by": approved_by,
    }
    return payload


def _declined(result: Result, missing: list[str], fmt: str) -> dict[str, Any]:
    payload = envelope(result, "The user declined the export. Nothing was written.")
    payload["export"] = {"written": False, "format": fmt, "declined": True, "not_found": missing}
    return payload

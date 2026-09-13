"""A plain REST view of the tender queries, for clients that are not models.

`/mcp` answers a model. This answers a pipeline — something that polls on a schedule, branches
on what comes back, and cannot ask a follow-up question. The two differ in exactly one way that
matters: **a failure here is an HTTP status**. Over JSON-RPC a tool-level refusal arrives inside
a `200`, which a workflow engine reads as success, and a `-32001` is something it can neither
branch on nor retry correctly. So every way a request can fail gets its own status, and they
divide on the only line an automated caller cares about — whether retrying could ever work:

| status | meaning | retry? |
|---|---|---|
| 401 | no credential, or one we do not know | no, fix the token |
| 403 | known credential, insufficient scope | no, never |
| 422 | arguments cannot be served as written | no, fix the request |
| 503 | the server is fine, its data is not | **yes**, this is a cold start |

503 is the one that earns its place: this deploy re-ingests at boot, so "no data yet" is
genuinely transient and a caller that backs off will succeed. Everything in 4xx will fail
identically forever, which is why a validation bug surfacing as a 500 would be the expensive
kind of wrong — a pipeline would retry a malformed request three times and log it as flaky.

The routes take the same arguments as the MCP tools, with the same names and the same meanings,
and return the same envelope — `notes` included. The caveats matter *more* here, not less:
no model is reading the prose and no human is either, so a triage decision made from this data
has to be explainable from the payload alone, six months later.

Query logic is not duplicated. These handlers call `tenders.py`, the same module the MCP tools
call. What lives here is the scope gate, the exception-to-status map, and the one deliberate
difference in the parameter list — see `search_tenders` on why `region` is absent.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from contextlib import closing
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.responses import JSONResponse

from . import auth, scopes
from . import tenders as queries
from .auth import AuthError, Token
from .db import DEFAULT_LIMIT, MAX_LIMIT, DatabaseMissingError, MissingProvenanceError
from .scopes import ScopeError
from .tools.deps import OpenConnection
from .tools.notes import contact_note, envelope

#: Versioned from the first route, so a later shape change need not break a deployed workflow.
PREFIX = "/v1"

#: What the caller needs to reach these routes at all — the same baseline `/mcp` enforces.
#: Held here rather than imported from `app.py`, which imports this module.
BASELINE_SCOPE = scopes.READ

# The same parameters the MCP tools take, described for a person reading OpenAPI rather than a
# model choosing a tool. The behaviour they describe is identical; only the audience differs.
_KEYWORDS = (
    "Words that must ALL appear in the notice title, description or buyer name. Keyword "
    "matching only — no synonyms, and OR, NEAR and quoted phrases are treated as ordinary "
    "words rather than syntax. Extra words only narrow the search."
)
_CATEGORY = "Procurement category: Goods, Services, Construction, or Services related to goods."
_CLOSING_BEFORE = (
    "Return only notices closing on or before this date, as YYYY-MM-DD. The whole day is "
    "included. Closing times in the source carry no timezone, so do not convert them."
)
_INCLUDE_CONTACT = (
    "Include the buyer's name, email and phone. This is personal data: it requires the `pii` "
    "scope, and the request is refused with 403 without it."
)


def caller(request: Request) -> Token:
    """Authenticate the request against the baseline scope, or raise `AuthError`.

    Goes through `auth.resolve`, the same call `BearerAuth` makes for `/mcp`, so the two
    surfaces cannot answer different statuses for the same credential. It has to be a
    dependency rather than that ASGI middleware: `BearerAuth` wraps the MCP mount, and these
    routes are registered before it precisely so they match first.
    """
    return auth.resolve(
        request.app.state.tokens, request.headers.get("authorization"), BASELINE_SCOPE
    )


def as_http_errors[F: Callable[..., Any]](fn: F) -> F:
    """Map query-layer exceptions to statuses, the way `as_mcp_errors` maps them to codes.

    Deliberately a decorator on the two handlers rather than an app-wide exception handler.
    An app-wide one for `ValueError` would also catch anything raised inside the MCP mount,
    where a genuine bug would stop being a 500 and start looking like a caller error — the
    precise failure this surface exists to avoid, moved one layer down.

    `functools.wraps` is load-bearing: FastAPI builds the route signature by inspection, and
    `__wrapped__` is what keeps it seeing the real parameters instead of `*args, **kwargs`.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except ScopeError as error:
            # The MCP tool answers this as `-32002` in a 200, which is right for a model: it
            # can read the remedy and explain it. A pipeline cannot, so it has to be a status.
            return _refused(AuthError(403, auth.INSUFFICIENT_SCOPE, str(error)))
        except (DatabaseMissingError, MissingProvenanceError) as error:
            # 503 and not 500: the process is fine, the data is not, and on this deploy that
            # is a cold start re-ingesting. Retrying is the correct response, and `/readyz`
            # says the same thing the same way.
            return _body("data_unavailable", str(error), 503)
        except ValueError as error:
            # The class `errors.py` maps to `-32001`: an unparseable date, keywords with no
            # searchable words. FastAPI already answers 422 for what the signature can check,
            # so both arrive as one status and a caller needs one rule rather than two.
            return _body("invalid_argument", str(error), 422)

    return wrapper  # type: ignore[return-value]


def router(open_connection: OpenConnection) -> APIRouter:
    """The tender routes, closed over a way to reach the database."""
    api = APIRouter(prefix=PREFIX, tags=["tenders"])

    @api.get("/tenders/search", summary="Search open tender notices")
    @as_http_errors
    def search_tenders(
        token: Annotated[Token, Depends(caller)],
        keywords: Annotated[str | None, Query(description=_KEYWORDS)] = None,
        category: Annotated[str | None, Query(description=_CATEGORY)] = None,
        closing_before: Annotated[str | None, Query(description=_CLOSING_BEFORE)] = None,
        limit: Annotated[
            int, Query(ge=1, le=MAX_LIMIT, description=f"Rows to return, 1–{MAX_LIMIT}.")
        ] = DEFAULT_LIMIT,
        region: Annotated[str | None, Query(include_in_schema=False)] = None,
    ) -> Any:
        """Search currently open tender notices.

        `region` is deliberately not a filter here, though the MCP tool offers one. That filter
        drops every notice whose `regionsOfDelivery` is blank in the source — 126 of 936 on the
        live data — and reports the count in `coverage` so a reader can notice it and work
        around it. A pipeline has no reader. Here the same filter would be an invisible
        retrieval hole: notices that silently never reach triage, with nothing downstream able
        to tell they existed. Filter on `regions_of_delivery` in the returned rows instead,
        where a blank is visible as a blank.

        It is still accepted as a parameter, only to be **refused**. Ignoring it silently would
        rebuild the same hole one level up and make it worse: someone porting a call from the
        MCP surface would pass `region`, get unfiltered results, and have no way to tell the
        filter never ran. Unlisted in the schema, 422 when passed.
        """
        if region is not None:
            raise ValueError(
                "region is not a filter on this route, and was not applied. It excludes every "
                "notice that states no region — 126 of 936 on the live data — which a pipeline "
                "cannot notice. Drop the parameter and filter on the `regions_of_delivery` "
                "field of the returned rows, where a blank is visible as a blank."
            )
        with scopes.granted(token.scopes, subject=token.subject), closing(open_connection()) as db:
            result = queries.search_tenders(
                db,
                keywords=keywords,
                category=category,
                closing_before=closing_before,
                limit=limit,
            )
        return envelope(result)

    @api.get("/tenders/{reference_number}", summary="Fetch one tender notice in full")
    @as_http_errors
    def get_tender(
        token: Annotated[Token, Depends(caller)],
        reference_number: Annotated[
            str, Path(description="The notice's exact reference number, e.g. 'cb-51-20733894'.")
        ],
        include_contact: Annotated[bool, Query(description=_INCLUDE_CONTACT)] = False,
    ) -> Any:
        """Fetch one notice by exact reference number.

        An unknown reference returns `200` with an empty `rows` list, not `404` — matching the
        MCP tool, whose description promises that "an unknown one returns no rows rather than
        an error". The provenance comes back either way, so a caller can tell "this snapshot
        does not contain it" from "the lookup never happened", which a bare 404 would conflate.
        """
        with scopes.granted(token.scopes, subject=token.subject):
            # The identical gate the MCP tool uses, so there is one rule about `pii` and not
            # two. Only the shape of the refusal differs.
            if include_contact:
                scopes.require(scopes.PII)
            with closing(open_connection()) as db:
                result = queries.get_tender(db, reference_number, include_contact=include_contact)
        return envelope(result, contact_note(included=include_contact, found=bool(result.rows)))

    return api


def install(app: FastAPI, open_connection: OpenConnection, tokens: tuple[Token, ...]) -> None:
    """Register the routes, and the one handler that has to be app-wide.

    `AuthError` is raised by the `caller` dependency, which runs before any handler body, so
    `as_http_errors` cannot see it. Registering it app-wide is safe: `BearerAuth` catches its
    own refusals and never lets one propagate this far.
    """
    app.state.tokens = tokens
    app.include_router(router(open_connection))
    app.add_exception_handler(AuthError, _auth_refused)
    app.add_exception_handler(RequestValidationError, _invalid_request)


async def _auth_refused(_: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, AuthError)
    return _refused(error)


async def _invalid_request(_: Request, error: Exception) -> JSONResponse:
    """FastAPI's own 422, rewritten into the one error shape this surface returns.

    Signature validation (`limit` out of range, a missing path parameter) and query-layer
    validation (an unparseable date) are the same failure to a caller and already share a
    status; left alone they would arrive in two different body shapes, so a pipeline logging
    the reason would need a branch to read it. `detail` is kept alongside, because pydantic
    names the offending field more precisely than a sentence can.
    """
    assert isinstance(error, RequestValidationError)
    return JSONResponse(
        {
            "error": "invalid_argument",
            "error_description": "one or more parameters are invalid",
            "detail": jsonable_encoder(error.errors()),
        },
        status_code=422,
    )


def _refused(error: AuthError) -> JSONResponse:
    """A refusal in the body shape `/mcp` already uses, challenge header included."""
    response = _body(error.code, error.description, error.status)
    response.headers["WWW-Authenticate"] = auth.challenge(error)
    return response


def _body(code: str, description: str, status: int) -> JSONResponse:
    return JSONResponse({"error": code, "error_description": description}, status_code=status)

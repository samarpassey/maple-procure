"""The FastAPI host: health, version, the REST routes, and the MCP endpoint — all behind a
bearer token except the health pair.

Two surfaces share one database and one auth boundary. `/mcp` answers a model; `/v1/*` answers
a pipeline that cannot read prose or ask a follow-up question, so its refusals are HTTP statuses
rather than JSON-RPC codes. Both authenticate through `auth.resolve`. See `rest.py`.

Two layers of refusal, and they answer different questions:

- **HTTP 401/403 at `/mcp`** — may you talk to this server at all? No token, a token we do not
  know, or a token without the baseline `read` scope never reaches the MCP machinery.
- **JSON-RPC `-32002` inside a 200** — you may talk, but not do *that*. `pii` and `export` are
  checked in the tool handlers, where the refusal reaches the model as a readable error with a
  remedy rather than as a transport failure it cannot interpret.

`/healthz`, `/readyz` and `/version` sit outside the guarded mount: a platform health check
arrives with no credentials, and a health endpoint that 401s marks the deploy unhealthy forever.
The REST routes are registered before the mount for the same routing reason, but are not
unauthenticated by it — each carries its own bearer dependency.

`/healthz` and `/readyz` are split because they answer different questions and only one of them
can be the platform's health check. See each one's docstring.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import auth, db, observability, rest, scopes, tools
from .auth import AuthError, Token, TokenConfigError
from .confirm import ConfirmationStore
from .db import DEFAULT_DB
from .server import MCP_SPEC_REVISION, SERVER_NAME, build_server

#: Every caller needs this much to use the endpoint at all; `pii` and `export` are per-tool.
#: Defined in `rest.py`, which cannot import this module without a cycle.
BASELINE_SCOPE = rest.BASELINE_SCOPE

MCP_PATH = "/mcp"

#: The hostname the server is reached on. The SDK turns on DNS-rebinding protection when this
#: looks like localhost, so a deployed instance must set it to its public name.
HOST_ENV = "MAPLE_PROCURE_HOST"
DEFAULT_HOST = "127.0.0.1"


class BearerAuth:
    """Authenticate, authorise, and publish the caller's scopes for the request.

    Pure ASGI rather than a FastAPI dependency because it wraps a mounted Starlette app whose
    routes FastAPI does not own. It wraps *only* the MCP mount, so the health endpoints stay
    reachable without a credential.
    """

    def __init__(
        self, app: ASGIApp, tokens: tuple[Token, ...], logger: logging.Logger | None = None
    ) -> None:
        self.app = app
        self.tokens = tokens
        self.logger = logger or logging.getLogger(observability.LOGGER_NAME)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        header = next(
            (value.decode() for key, value in scope["headers"] if key == b"authorization"), None
        )
        try:
            token = auth.resolve(self.tokens, header, BASELINE_SCOPE)
        except AuthError as error:
            # Refusals never reach the tool middleware, so they are logged here or nowhere.
            observability.log_auth_event(
                self.logger, outcome=f"refused_{error.status}", reason=error.code
            )
            response = JSONResponse(
                {"error": error.code, "error_description": error.description},
                status_code=error.status,
                headers={"WWW-Authenticate": auth.challenge(error)},
            )
            await response(scope, receive, send)
            return
        # Scopes are published for the duration of the downstream call. Verified that this
        # reaches the tool handlers: the streamable-HTTP manager runs the request's work in a
        # task it spawns, and both that spawn and the SDK's sync-handler thread carry context.
        with scopes.granted(token.scopes, subject=token.subject):
            await self.app(scope, receive, send)


def create_app(
    db_path: Path | str = DEFAULT_DB,
    *,
    tokens: tuple[Token, ...] | None = None,
    host: str | None = None,
    store: ConfirmationStore | None = None,
    export_dir: Path | str = tools.DEFAULT_EXPORT_DIR,
) -> FastAPI:
    """Build the host application.

    `tokens` is injectable so tests never depend on the environment; passing `()` explicitly is
    how a test builds a server nobody can authenticate to. When it is not passed, the
    environment must supply at least one token — an HTTP server with no usable credential is
    misconfigured, and failing at startup beats serving 401 to everyone including its owner.
    """
    resolved = auth.load_tokens() if tokens is None else tokens
    if tokens is None and not resolved:
        raise TokenConfigError(
            f"{auth.TOKENS_ENV} is not set, so no caller could authenticate. Set it to "
            "'subject:secret:scope,scope' entries, e.g. "
            f'{auth.TOKENS_ENV}="local:$(openssl rand -hex 16):read,pii"'
        )

    observability.configure()
    mcp = build_server(db_path, store=store, export_dir=export_dir)
    # The MCP app owns the full `/mcp` path and is mounted at the root, rather than owning "/"
    # and being mounted at `/mcp`. The latter reads better but makes Starlette 307 a POST to
    # `/mcp` over to `/mcp/`, and a redirected POST is exactly the kind of thing an MCP client
    # will not follow. Stateless because the protocol is: there is no Mcp-Session-Id, and it
    # keeps a token's scopes confined to the one request that presented it.
    mcp_app = mcp.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        host=host if host is not None else os.environ.get(HOST_ENV, DEFAULT_HOST),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # The session manager's task group starts here. Without it every POST to /mcp fails
        # with "Task group is not initialized".
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = FastAPI(
        title="MapleProcure",
        version=_version(),
        description="MCP server over Canada's public tender and award data.",
        lifespan=lifespan,
    )

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Liveness only. Deliberately does not touch the database.

        On a host with an ephemeral disk the database is rebuilt at boot, so a health check
        that opened it would fail every cold start and the deploy would never come up.
        """
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        """Readiness: is there anything to answer *with*?

        Split from `/healthz` because only one of the two can be the platform health check, and
        that one has to stay cheap and true while the database rebuilds at boot — otherwise the
        deploy never comes up. The cost of that is a liveness check which still says `ok` when
        an ingest has failed and every tool call is about to return `-32003`. So the failure
        this endpoint exists to catch is precisely the one `/healthz` is designed not to see:
        the process is alive and has nothing to serve. Point external monitoring here.

        Deliberately sync, so the sqlite reads run in a threadpool rather than on the event
        loop.
        """
        try:
            connection = db.open_db(db_path)
        except db.DatabaseMissingError as error:
            return _not_ready(str(error))
        try:
            sources = {
                table: db.provenance(connection, table).as_dict() for table in db.SOURCE_NAMES
            }
        except db.MissingProvenanceError as error:
            return _not_ready(str(error))
        finally:
            connection.close()
        # A recorded run that loaded nothing is not readiness. It means the source answered and
        # the parse produced no rows, which serves empty results rather than an honest failure.
        empty = sorted(name for name, source in sources.items() if not source["source_row_count"])
        if empty:
            return _not_ready(f"ingested, but no rows loaded for: {', '.join(empty)}")
        return JSONResponse({"status": "ready", "sources": sources})

    @app.get("/version")
    async def version() -> dict[str, str]:
        return {
            "name": SERVER_NAME,
            "version": _version(),
            "mcp_spec_revision": MCP_SPEC_REVISION,
            "transport": "streamable-http",
        }

    # Before the mount, so these match first — same reason the health routes are above. They
    # are not left unauthenticated by that, though: each carries a bearer dependency of its
    # own, going through the same `auth.resolve` the mount's middleware uses.
    rest.install(app, lambda: db.open_db(db_path), resolved)

    # Mounted last and at the root, so every route above matches first and everything else
    # — `/mcp` included — lands behind the token.
    app.mount("/", BearerAuth(mcp_app, resolved))
    return app


def _not_ready(reason: str) -> JSONResponse:
    """503, not 500: the process is fine, the data is not, and a monitor should keep retrying.

    The reason is echoed because these messages are authored in `db.py` and say what to do
    about it — a monitor's alert is more useful carrying "run `make ingest`" than a bare code.
    """
    return JSONResponse({"status": "unavailable", "reason": reason}, status_code=503)


def _version() -> str:
    from . import __version__

    return __version__

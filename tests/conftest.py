"""Shared fixtures.

The test database is built once per session from the committed sample CSVs. No network, and
no dependency on anyone having run `make ingest`.
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from mcp.client.session import ClientSession
from mcp.shared.memory import create_client_server_memory_streams
from mcp_types import ElicitResult
from wire import http_client

from maple_procure import auth, ingest, observability, scopes, server
from maple_procure import db as db_module
from maple_procure.app import create_app
from maple_procure.confirm import ConfirmationStore
from maple_procure.sources import AWARDS_CURRENT_FY, OPEN_TENDERS

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_TENDERS = FIXTURES / "sample_tenders.csv"
SAMPLE_AWARDS = FIXTURES / "sample_awards.csv"


@pytest.fixture(scope="session")
def fixture_db_path(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("db") / "fixture.sqlite"
    connection = ingest.connect(path)
    for source, csv_path in ((OPEN_TENDERS, SAMPLE_TENDERS), (AWARDS_CURRENT_FY, SAMPLE_AWARDS)):
        ingest.ingest_source(connection, source, ingest.local_download(csv_path))
    connection.commit()
    connection.close()
    return path


@pytest.fixture
def conn(fixture_db_path):
    """A read-only connection to the fixture database."""
    connection = db_module.open_db(fixture_db_path)
    yield connection
    connection.close()


@pytest.fixture
def log_stream():
    """Capture the telemetry logger's output, and put its handlers back afterwards.

    The logger is module-level and `configure()` is idempotent per stream, so without the
    save/restore a test's buffer would keep receiving lines from every later test.
    """
    logger = logging.getLogger(observability.LOGGER_NAME)
    saved = logger.handlers[:]
    logger.handlers.clear()
    buffer = io.StringIO()
    observability.configure(buffer)
    yield buffer
    logger.handlers.clear()
    logger.handlers.extend(saved)


def log_records(buffer, event: str | None = None) -> list[dict]:
    """Parsed log lines, optionally filtered to one `event` kind."""
    records = [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip()]
    return [r for r in records if event is None or r.get("event") == event]


@pytest.fixture
def export_dir(tmp_path):
    """Where `export_report` writes in tests. Asserted on directly — the rules require
    checking the filesystem, not just what the tool claimed."""
    return tmp_path / "exports"


@pytest.fixture
def store():
    """A confirmation store with a settable clock, so expiry is testable without sleeping."""
    return ConfirmationStore(keys=[b"k" * 32])


@pytest.fixture
def mcp_server(fixture_db_path, store, export_dir):
    """The real server, pointed at the fixture database and a temporary export directory."""
    return server.build_server(fixture_db_path, store=store, export_dir=export_dir)


@pytest.fixture
def clocked_server(fixture_db_path, export_dir):
    """`(server, advance)` — a server whose confirmation clock moves on demand.

    The handle TTL is five minutes; a test that proved expiry by sleeping through it would be
    unusable. Returns a function that jumps the clock forward instead.
    """
    now = [1000.0]
    built = server.build_server(
        fixture_db_path,
        store=ConfirmationStore(keys=[b"k" * 32], ttl=300.0, clock=lambda: now[0]),
        export_dir=export_dir,
    )
    return built, lambda seconds: now.__setitem__(0, now[0] + seconds)


@pytest.fixture
def read_only_scopes():
    """The default posture: `read` and nothing else.

    Tests must not inherit whatever `MAPLE_PROCURE_SCOPES` the developer running them happens
    to have exported, or the PII gate would pass locally and fail in CI (or worse, the
    reverse). Every scope-sensitive test pins its scopes explicitly.
    """
    with scopes.granted({scopes.READ}) as granted:
        yield granted


async def _accept_elicitation(context, params):
    """Stand-in for a user clicking yes. Only its presence matters for capability detection."""
    return ElicitResult(action="accept", content={"confirm": True})


@asynccontextmanager
async def _connected(mcp_server, *, elicitation: bool = False) -> AsyncIterator[ClientSession]:
    """A client session speaking `2026-07-28` to the server over in-memory streams.

    Goes through the real protocol, so it sees what a client sees: the negotiated version,
    the cache hints, and the serialised tool list. `discover()` rather than `initialize()` is
    what selects the 2026 wire — a legacy `initialize` handshake negotiates `2025-11-25`, and
    the SDK correctly strips 2026-era fields such as `ttlMs` from those responses.

    `elicitation=True` makes the client declare form elicitation, which is what tips
    `export_report` onto the MRTR path instead of returning a confirm-handle.
    """
    low = mcp_server._lowlevel_server
    async with create_client_server_memory_streams() as ((cr, cw), (sr, sw)):
        async with anyio.create_task_group() as task_group:
            task_group.start_soon(
                lambda: low.run(sr, sw, low.create_initialization_options(), raise_exceptions=True)
            )
            callback = _accept_elicitation if elicitation else None
            async with ClientSession(cr, cw, elicitation_callback=callback) as session:
                await session.discover()
                yield session
            task_group.cancel_scope.cancel()


#: Tokens for the HTTP tests, one per interesting position on the boundary. The secrets are
#: fake and the subjects say what each is for.
HTTP_TOKENS = (
    auth.Token("analyst", "sec-analyst", frozenset({scopes.READ, scopes.PII})),
    auth.Token("basic", "sec-basic", frozenset({scopes.READ})),
    auth.Token("writer", "sec-writer", frozenset({scopes.READ, scopes.EXPORT})),
    auth.Token("scopeless", "sec-scopeless", frozenset({scopes.EXPORT})),
)


@pytest.fixture
def http_app(fixture_db_path, store, export_dir):
    """The host app on the fixture database, with tokens injected rather than read from env."""
    return create_app(
        fixture_db_path, tokens=HTTP_TOKENS, host="testserver", store=store, export_dir=export_dir
    )


@pytest.fixture
def http(http_app):
    """Use as `async with http() as client:` — same task-group reason as `connected`."""

    def factory():
        return http_client(http_app)

    return factory


@pytest.fixture
def connected(mcp_server):
    """Use as `async with connected() as client:`.

    Deliberately a context manager rather than an async fixture: anyio requires a task group
    to be exited by the task that entered it, and pytest-asyncio finalises async generator
    fixtures in a different task. Yielding a session from a fixture fails in teardown, after
    the assertions have already passed — a green test with a red exit.
    """

    def factory(*, elicitation: bool = False):
        return _connected(mcp_server, elicitation=elicitation)

    return factory

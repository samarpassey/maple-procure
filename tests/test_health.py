"""The three endpoints that answer without a credential, and what each one means.

Split from `test_app.py` when it outgrew the file cap: that file is the auth boundary, this
one is the endpoints deliberately outside it. The distinction worth protecting here is
between `/healthz` and `/readyz` — liveness stays true while the database rebuilds at boot,
readiness does not, and a monitor watching the wrong one reports green while every tool call
fails. `test_healthz_and_readyz_disagree_when_the_data_is_missing` is that difference.
"""

from __future__ import annotations

from wire import http_client

from maple_procure import auth, ingest
from maple_procure import db as db_module
from maple_procure.app import create_app
from maple_procure.server import MCP_SPEC_REVISION
from maple_procure.sources import AWARDS_CURRENT_FY, OPEN_TENDERS


async def test_healthz_is_reachable_without_a_token(http):
    # A platform health check has no credential. One that 401s marks the deploy permanently
    # unhealthy, and nothing else about the service ever gets a chance to work.
    async with http() as client:
        response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_healthz_does_not_touch_the_database(tmp_path):
    # The deploy target rebuilds the database at boot; a health check that opened it would fail
    # every cold start. Pointed at a path that does not exist, health must still be ok.
    app = create_app(tmp_path / "absent.sqlite", tokens=(), host="testserver")
    async with http_client(app) as client:
        response = await client.get("/healthz")
    assert response.status_code == 200


async def test_readyz_is_reachable_without_a_token(http):
    # External monitoring has no credential either, and this is the endpoint it should watch.
    async with http() as client:
        response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


async def test_readyz_reports_provenance_for_every_source(http):
    # Readiness is per-source: one loaded table and one missing is not ready, so the monitor
    # needs to see both. These are the same figures the tools report as `as_of`.
    async with http() as client:
        response = await client.get("/readyz")
    sources = response.json()["sources"]
    assert set(sources) == set(db_module.SOURCE_NAMES)
    for source in sources.values():
        assert source["as_of"]
        assert source["source_row_count"] > 0


async def test_readyz_fails_when_the_database_is_absent(tmp_path):
    # The failure `/healthz` is designed not to see: process up, nothing to serve. A monitor
    # watching only liveness would call this healthy while every tool call returns -32003.
    app = create_app(tmp_path / "absent.sqlite", tokens=(), host="testserver")
    async with http_client(app) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert "make ingest" in response.json()["reason"]


async def test_healthz_and_readyz_disagree_when_the_data_is_missing(tmp_path):
    # The whole reason the two endpoints exist separately. If this ever passes with both the
    # same, one of them has become redundant and the split should go.
    app = create_app(tmp_path / "absent.sqlite", tokens=(), host="testserver")
    async with http_client(app) as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/readyz")).status_code == 503


async def test_readyz_fails_when_a_source_ingested_no_rows(tmp_path):
    # A recorded run that loaded nothing is not readiness — the tools would serve empty
    # results rather than fail honestly.
    path = tmp_path / "empty.sqlite"
    connection = ingest.connect(path)
    for source in (OPEN_TENDERS, AWARDS_CURRENT_FY):
        connection.execute(
            "INSERT INTO ingest_runs (source_name, source_url, last_modified, sha256, "
            "byte_count, row_count, ingested_at) VALUES (?, ?, NULL, ?, 0, 0, ?)",
            (source.name, source.url, "0" * 64, "2026-08-16T00:00:00+00:00"),
        )
    connection.commit()
    connection.close()
    app = create_app(path, tokens=(), host="testserver")
    async with http_client(app) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert "no rows loaded" in response.json()["reason"]


async def test_version_reports_the_spec_revision(http):
    async with http() as client:
        body = (await client.get("/version")).json()
    assert body["mcp_spec_revision"] == MCP_SPEC_REVISION
    assert body["transport"] == "streamable-http"


async def test_version_leaks_no_configuration(http):
    async with http() as client:
        body = (await client.get("/version")).text
    assert "sec-" not in body and auth.TOKENS_ENV not in body

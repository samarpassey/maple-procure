"""Shared fixtures.

The test database is built once per session from the committed sample CSVs. No network, and
no dependency on anyone having run `make ingest`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from maple_procure import db as db_module
from maple_procure import ingest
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

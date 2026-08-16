"""What the tool handlers need from the outside world.

Exactly one thing: a way to get a database connection. Handlers take it as an argument rather
than importing a module-level connection, which keeps them testable against a fixture database
and keeps the connection lifecycle in one place.

A connection per call is deliberate. The SDK runs synchronous tool handlers in a worker thread
(`anyio.to_thread.run_sync`), and `sqlite3` connections have thread affinity, so a shared one
would be a latent bug. Opening a read-only SQLite connection costs microseconds.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

#: Returns a fresh read-only connection. The caller closes it.
OpenConnection = Callable[[], sqlite3.Connection]

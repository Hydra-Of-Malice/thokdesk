"""Engine construction and time helpers shared by the store.

SQLite gets WAL mode (file databases), a busy timeout so concurrent writers wait instead of
failing, and foreign keys. In-memory SQLite (``sqlite://``) shares one connection across the
process so every ``Store`` call sees the same database; it is meant for single-threaded tests.
Any other URL (``postgresql+psycopg://...``) is passed to SQLAlchemy unchanged; install the
optional extra with ``uv sync --extra postgres``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool

_BUSY_TIMEOUT_MS = 30_000


def make_engine(database_url: str) -> Engine:
    """Create an engine for ``database_url`` with the settings described in the module docstring."""
    url = make_url(normalize_database_url(database_url))
    if url.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True)
    in_memory = url.database in (None, "", ":memory:")
    if in_memory:
        engine = create_engine(url, poolclass=StaticPool, connect_args={"check_same_thread": False})
    else:
        engine = create_engine(url, connect_args={"timeout": _BUSY_TIMEOUT_MS / 1000})
    event.listen(engine, "connect", partial(_sqlite_on_connect, wal=not in_memory))
    return engine


def normalize_database_url(database_url: str) -> str:
    """Point bare ``postgres://`` / ``postgresql://`` URLs (what Render, Neon and Heroku hand
    out) at the psycopg 3 driver this project installs; other URLs are returned unchanged."""
    for prefix in ("postgres://", "postgresql://"):
        if database_url.startswith(prefix):
            return "postgresql+psycopg://" + database_url.removeprefix(prefix)
    return database_url


def _sqlite_on_connect(dbapi_connection: Any, _record: Any, *, wal: bool) -> None:
    cursor = dbapi_connection.cursor()
    try:
        if wal:
            cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def utc_now() -> datetime:
    """The current time as an aware UTC datetime."""
    return datetime.now(UTC)

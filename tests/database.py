"""Pick the database the store and app tests run against.

Tests run on SQLite by default. Set ``THOKDESK_TEST_DATABASE_URL`` (for example
``postgresql+psycopg://thokdesk:thokdesk@localhost:55432/thokdesk``) to run the same tests on
PostgreSQL; each test then starts from an empty schema. CI runs both.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine

from thokdesk.orders.tables import metadata

ENV_VAR = "THOKDESK_TEST_DATABASE_URL"


def database_url(sqlite_url: str) -> str:
    """``sqlite_url``, or the configured test server with every ThokDesk table dropped."""
    url = os.environ.get(ENV_VAR, "").strip()
    if not url:
        return sqlite_url
    engine = create_engine(url)
    try:
        metadata.drop_all(engine)
    finally:
        engine.dispose()
    return url

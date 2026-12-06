"""Store fixtures: an in-memory SQLite store and a file-backed WAL store for thread tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.database import database_url
from tests.orders.factories import Clock
from thokdesk.orders import Store


@pytest.fixture
def clock() -> Clock:
    """A fake clock shared with the store."""
    return Clock()


@pytest.fixture
def store(clock: Clock) -> Iterator[Store]:
    """A fresh in-memory store (``sqlite://``)."""
    db = Store(database_url("sqlite://"), clock=clock)
    db.create_all()
    yield db
    db.close()


@pytest.fixture
def file_store(tmp_path: Path) -> Iterator[Store]:
    """A file-backed store in WAL mode, safe to share between threads."""
    db = Store(database_url(f"sqlite:///{tmp_path / 'thokdesk.db'}"))
    db.create_all()
    yield db
    db.close()

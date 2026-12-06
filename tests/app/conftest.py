"""App test fixtures: the seed world, a file-backed store, an offline runtime and a web client.

The runtime uses the real sibling modules (orders, rules, pricing, replies, matching, intake,
parsing). Tests that need one of them skip if it cannot be imported.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.app.support import SEED_DIR, WebClient, make_settings
from tests.database import database_url
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.world import World

PIPELINE_MODULES = ("orders", "rules", "pricing", "replies", "matching", "intake", "parsing")


@pytest.fixture(autouse=True)
def _no_dashboard_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own OWNER_DASHBOARD_TOKEN must not leak into the tests."""
    monkeypatch.delenv("OWNER_DASHBOARD_TOKEN", raising=False)


@pytest.fixture(scope="session")
def world() -> World:
    """The committed synthetic world (or a generated one if the seed is missing)."""
    data = pytest.importorskip("thokdesk.data")
    if SEED_DIR.is_dir() and any(SEED_DIR.iterdir()):
        return data.load_world(SEED_DIR)
    return data.generate_world()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Offline settings with a file-backed SQLite database (safe across worker threads)."""
    return make_settings(database_url(f"sqlite:///{(tmp_path / 'thokdesk.db').as_posix()}"))


@pytest.fixture
def runtime(settings: Settings, world: World) -> Iterator[Runtime]:
    """A runtime wired from the real modules with fake providers and no WhatsApp client."""
    for name in PIPELINE_MODULES:
        pytest.importorskip(f"thokdesk.{name}")
    rt = build_runtime(settings, world=world, whatsapp=None)
    yield rt
    rt.store.close()


@pytest.fixture
def client(runtime: Runtime) -> Iterator[WebClient]:
    """A test client around ``create_app`` with the runtime injected (lifespan runs)."""
    app = create_app(runtime.settings, runtime=runtime)
    with WebClient(app) as web:
        yield web

"""Live tests are opt-in: they run only with ``-m live``, even when API keys are configured.

A developer's ``.env`` may hold real keys, and a plain ``pytest`` run must not spend credits.
"""

from __future__ import annotations

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip ``@pytest.mark.live`` tests unless the mark expression selects them."""
    expression = config.getoption("markexpr") or ""
    if "live" in expression and "not live" not in expression:
        return
    skip = pytest.mark.skip(reason="live test: run with `pytest -m live`")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)

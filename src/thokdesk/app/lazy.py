"""Lazy access to sibling modules that are built in parallel with the app."""

from __future__ import annotations

import importlib
from types import ModuleType


def mod(name: str) -> ModuleType:
    """Import ``thokdesk.<name>`` on first use, so the app imports even if a module is broken."""
    return importlib.import_module(f"thokdesk.{name}")

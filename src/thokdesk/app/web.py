"""Shared web plumbing: the runtime dependency and the Jinja2 templates."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.templating import Jinja2Templates

from thokdesk.app.runtime import Runtime
from thokdesk.app.views import inr

APP_DIR = Path(__file__).parent
STATIC_DIR = APP_DIR / "static"

templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["inr"] = inr


def get_runtime(request: Request) -> Runtime:
    """FastAPI dependency: the process runtime, or 503 if it failed to start."""
    runtime: Runtime | None = request.app.state.runtime
    if runtime is None:
        raise HTTPException(
            status_code=503, detail=request.app.state.startup_error or "ThokDesk is not ready"
        )
    return runtime

"""The FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from thokdesk import __version__
from thokdesk.app import (
    routes_api,
    routes_api_actions,
    routes_chat,
    routes_demo,
    routes_exports,
    routes_followups,
    routes_insights,
    routes_kiro,
    routes_ledger,
    routes_legal,
    routes_marketplace,
    routes_master,
    routes_ops,
    routes_owner,
    routes_replenishment,
    routes_settings,
    routes_webhook,
    routes_whatsapp,
)
from thokdesk.app.observability import RequestIdMiddleware
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.app.security import dashboard_token, is_exposed
from thokdesk.app.web import STATIC_DIR
from thokdesk.config import Settings, get_settings

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, *, runtime: Runtime | None = None) -> FastAPI:
    """Build the ThokDesk web app.

    Routes: ``GET/POST /webhook/whatsapp``, ``GET /chat``, ``POST /chat/{sender}``,
    ``GET /owner``, ``POST /owner/orders/{id}/approve|reject``, ``GET /orders/{id}.json`` and
    ``GET /health``. ``runtime`` can be injected (tests); otherwise it is built from settings.
    If building fails, the app still starts so ``/health`` can report why (503).
    """
    settings = settings or (runtime.settings if runtime else get_settings())
    startup_error: str | None = None
    if runtime is None:
        try:
            runtime = build_runtime(settings)
        except Exception as exc:
            log.exception("ThokDesk could not build its runtime")
            startup_error = f"{type(exc).__name__}: {exc}"

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        warm: asyncio.Task[None] | None = None
        sweeper: asyncio.Task[None] | None = None
        if runtime is not None:
            await runtime.worker.start()
            warm = asyncio.create_task(asyncio.to_thread(runtime.warm))
            await asyncio.to_thread(runtime.replay_inbox)
            sweeper = asyncio.create_task(_sweep_forever(runtime))
        _warn_if_exposed(settings)
        yield
        if runtime is not None:
            if sweeper is not None:
                sweeper.cancel()
            if warm is not None:
                await asyncio.wait({warm}, timeout=1.0)
            await runtime.worker.stop()
            await asyncio.to_thread(runtime.close_graph)
            if runtime.whatsapp is not None:
                runtime.whatsapp.close()

    app = FastAPI(
        title="ThokDesk",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    origins = [o.strip() for o in settings.cors_allow_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["Content-Disposition", "X-Export-Batch", "X-Export-Count"],
        )
    app.add_middleware(RequestIdMiddleware)
    app.state.settings = settings
    app.state.runtime = runtime
    app.state.startup_error = startup_error
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(routes_webhook.router)
    app.include_router(routes_owner.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_ops.router)
    app.include_router(routes_whatsapp.router)
    app.include_router(routes_api.router)
    app.include_router(routes_api_actions.router)
    app.include_router(routes_kiro.router)
    app.include_router(routes_master.router)
    app.include_router(routes_ledger.router)
    app.include_router(routes_exports.router)
    app.include_router(routes_followups.router)
    app.include_router(routes_insights.router)
    app.include_router(routes_replenishment.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_legal.router)
    app.include_router(routes_demo.router)
    app.include_router(routes_marketplace.router)

    @app.get("/", include_in_schema=False)
    async def index() -> RedirectResponse:
        return RedirectResponse("/owner")

    @app.get("/health")
    async def health(request: Request) -> JSONResponse:
        """Liveness for Render: 200 when the runtime exists, 503 when it failed to build."""
        rt: Runtime | None = request.app.state.runtime
        if rt is None:
            return JSONResponse(
                {"status": "error", "error": request.app.state.startup_error}, status_code=503
            )
        body: dict[str, Any] = {
            "status": "ok" if rt.ready else ("degraded" if rt.warmup_error else "warming"),
            "version": __version__,
            "mode": settings.thokdesk_provider_mode,
            "whatsapp": rt.whatsapp is not None,
            "kill_switch": rt.pipeline.kill_switch,
            "queue": rt.worker.pending,
        }
        if rt.warmup_error:
            body["error"] = rt.warmup_error
        return JSONResponse(body)

    return app


async def _sweep_forever(runtime: Runtime) -> None:
    """Expire unanswered orders on the sweep cadence even when no message arrives."""
    interval = max(runtime.sweep_interval.total_seconds(), 1.0)
    while True:
        await asyncio.sleep(interval)
        await asyncio.to_thread(runtime.sweep)


def _warn_if_exposed(settings: Settings) -> None:
    if not settings.owner_login:
        log.warning(
            "OWNER_LOGIN is false: the owner dashboard, web chat and owner API are open to anyone."
        )
    elif is_exposed(settings) and not dashboard_token(settings):
        log.warning(
            "OWNER_DASHBOARD_TOKEN is not set: the owner dashboard and web chat answer "
            "503 until it is."
        )
    if settings.button_hmac_secret.startswith("change-me"):
        log.warning("BUTTON_HMAC_SECRET is the example value; set a long random secret.")

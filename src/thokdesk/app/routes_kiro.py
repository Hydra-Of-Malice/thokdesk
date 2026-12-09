"""``/api/v1/kiro/tools``: run the six read-only MCP tools from the website.

``GET /api/v1/kiro/tools`` lists them. ``POST /api/v1/kiro/tools/{name}`` takes the tool's
arguments as a JSON object and runs the same function body the MCP server runs
(``thokdesk.mcp_server.TOOL_FUNCTIONS``), through an HTTP client that calls this same app on
``127.0.0.1:$PORT`` with the owner token. The result is masked with ``redact_json`` exactly as
Kiro receives it, capped in size, and never contains the token. The route needs the same owner
login as the rest of ``/api/v1``, and nothing here can write.
"""

from __future__ import annotations

import inspect
import json
import os
import threading
import time
from collections import deque
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.security import require_owner
from thokdesk.mcp_server import TOOL_FUNCTIONS, finder_from_env, make_get
from thokdesk.privacy.redact import redact_json

router = APIRouter(prefix="/api/v1/kiro", tags=["kiro"], dependencies=[Depends(require_owner)])

RATE_LIMIT = 20
RATE_WINDOW_SECONDS = 60.0
MAX_RESULT_CHARS = 60_000
PREVIEW_CHARS = 4_000

_calls: dict[str, deque[float]] = {}
_lock = threading.Lock()


def _is_int(parameter: inspect.Parameter) -> bool:
    return parameter.annotation in (int, "int")  # a string when the module defers annotations


def describe_tools() -> list[dict[str, Any]]:
    """Each tool as ``{name, description, parameters: [{name, type, required}]}``."""
    tools = []
    for name, fn in TOOL_FUNCTIONS.items():
        parameters = [
            {
                "name": p.name,
                "type": "integer" if _is_int(p) else "string",
                "required": p.default is inspect.Parameter.empty,
            }
            for p in list(inspect.signature(fn).parameters.values())[1:]  # skip ``get``
        ]
        tools.append(
            {
                "name": name,
                "description": " ".join((fn.__doc__ or "").split()),
                "parameters": parameters,
            }
        )
    return tools


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()  # the entry the nearest proxy appended
    return request.client.host if request.client else "unknown"


def _check_rate(key: str, *, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _lock:
        hits = _calls.setdefault(key, deque())
        while hits and now - hits[0] >= RATE_WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= RATE_LIMIT:
            wait = max(1, int(RATE_WINDOW_SECONDS - (now - hits[0])) + 1)
            raise HTTPException(
                status_code=429,
                detail=f"At most {RATE_LIMIT} tool calls a minute; try again shortly",
                headers={"Retry-After": str(wait)},
            )
        hits.append(now)
        if len(_calls) > 1000:  # forget idle clients
            for stale in [k for k, v in _calls.items() if not v or now - v[-1] >= 60]:
                del _calls[stale]


def _http(request: Request) -> tuple[httpx.Client, bool]:
    """The client for the loopback call, and whether this call created (and must close) it."""
    injected = getattr(request.app.state, "kiro_http", None)
    if injected is not None:
        return injected, False
    settings = request.app.state.settings
    token = settings.owner_dashboard_token
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    port = os.environ.get("PORT", "8000").strip() or "8000"
    return httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, timeout=20.0), True


def _arguments(name: str, supplied: dict[str, Any]) -> dict[str, Any]:
    params = list(inspect.signature(TOOL_FUNCTIONS[name]).parameters.values())[1:]
    known = {p.name for p in params}
    unknown = sorted(set(supplied) - known)
    if unknown:
        raise HTTPException(422, f"{name} has no argument {', '.join(unknown)}")
    args: dict[str, Any] = {}
    for p in params:
        if p.name not in supplied or supplied[p.name] in (None, ""):
            if p.default is inspect.Parameter.empty:
                raise HTTPException(422, f"{name} needs {p.name}")
            continue
        value = supplied[p.name]
        if _is_int(p):
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise HTTPException(422, f"{p.name} must be a whole number") from None
        elif not isinstance(value, str):
            raise HTTPException(422, f"{p.name} must be text")
        else:
            value = value.strip()[:120]
        args[p.name] = value
    return args


def _run(request: Request, name: str, args: dict[str, Any]) -> Any:
    http, owned = _http(request)
    settings = request.app.state.settings
    try:
        result = TOOL_FUNCTIONS[name](make_get(http), **args)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            502, f"The desk answered {exc.response.status_code} for {exc.request.url.path}"
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"The desk could not be reached: {type(exc).__name__}") from exc
    finally:
        if owned:
            http.close()
    finder = finder_from_env() if settings.thokdesk_provider_mode == "live" else None
    return redact_json(result, finder)


def _cap(result: Any) -> Any:
    text = json.dumps(result, ensure_ascii=False)
    if len(text) <= MAX_RESULT_CHARS:
        return result
    return {"truncated": True, "characters": len(text), "preview": text[:PREVIEW_CHARS]}


@router.get("/tools")
async def list_tools() -> dict[str, Any]:
    """The six read-only tools the MCP server offers, with their parameters."""
    return {"read_only": True, "tools": describe_tools()}


@router.post("/tools/{name}")
async def run_tool(
    name: str, request: Request, args: Annotated[dict[str, Any] | None, Body()] = None
) -> dict[str, Any]:
    """Run one tool and return what Kiro would receive: the masked result."""
    if name not in TOOL_FUNCTIONS:
        raise HTTPException(404, f"No tool named {name}")
    clean = _arguments(name, args or {})
    _check_rate(_client_key(request))
    result = await run_in_threadpool(_run, request, name, clean)
    return {"tool": name, "arguments": clean, "masked": True, "result": _cap(result)}

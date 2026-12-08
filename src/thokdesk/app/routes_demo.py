"""``POST /api/v1/demo/reset``: put the shared demo back to seed stock with no open orders.

Off unless ``DEMO_RESET_TOKEN`` is set (the route then answers 404), and it needs that token as
a Bearer token, separate from the owner's password, so a scheduled job can call it without the
owner credential. See ``app.demo_reset`` for what it changes.
"""

from __future__ import annotations

import hmac
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.demo_reset import reset_demo
from thokdesk.app.runtime import Runtime
from thokdesk.app.web import get_runtime

router = APIRouter(prefix="/api/v1/demo", tags=["demo"])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


@router.post("/reset")
async def reset(
    runtime: RuntimeDep, authorization: Annotated[str, Header()] = ""
) -> dict[str, Any]:
    """Expire or cancel open orders and restore seed stock (needs ``DEMO_RESET_TOKEN``)."""
    token = runtime.settings.demo_reset_token
    if not token:
        raise HTTPException(status_code=404, detail="Not Found")
    scheme, _, given = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip(), token):
        raise HTTPException(status_code=401, detail="A valid reset token is required")
    return await run_in_threadpool(reset_demo, runtime)

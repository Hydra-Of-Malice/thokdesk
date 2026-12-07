"""Owner operations for WhatsApp under the JSON API."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.routes_api import RuntimeDep
from thokdesk.app.runtime import DELIVERY_FAILURE_EVENT
from thokdesk.app.security import require_owner
from thokdesk.channels.whatsapp import DELIVERY_FAILURE_HINTS
from thokdesk.channels.whatsapp_client import WhatsAppError, whatsapp_health

router = APIRouter(prefix="/api/v1", tags=["whatsapp"], dependencies=[Depends(require_owner)])


@router.get("/outbound/failures")
async def outbound_failures(
    runtime: RuntimeDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    after: Annotated[int | None, Query(ge=1, description="Older than this audit seq")] = None,
) -> dict[str, Any]:
    """Page through persisted WhatsApp delivery failures, newest first."""
    entries = await run_in_threadpool(
        runtime.store.audit_latest, DELIVERY_FAILURE_EVENT, before=after, limit=limit + 1
    )
    items = []
    for entry in entries[:limit]:
        payload = entry["payload"]
        items.append(
            {
                "seq": entry["seq"],
                "at": entry["created_at"],
                "code": payload["code"],
                "title": payload["title"],
                "details": payload.get("details"),
                "href": payload.get("href"),
                "message_id": payload["message_id"],
                "recipient_hash": payload["recipient_hash"],
                "hint": DELIVERY_FAILURE_HINTS.get(payload["code"]),
            }
        )
    return {"items": items, "next": items[-1]["seq"] if len(entries) > limit else None}


@router.get("/whatsapp/health")
async def health(runtime: RuntimeDep) -> dict[str, Any]:
    """Check WhatsApp sending health and webhook subscription in Meta Graph."""
    try:
        return await run_in_threadpool(whatsapp_health, runtime.whatsapp, runtime.settings)
    except WhatsAppError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

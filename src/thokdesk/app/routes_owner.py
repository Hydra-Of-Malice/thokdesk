"""Owner dashboard: approval queue, order detail with audit trail, kill switch, order JSON.

Approve and Reject do not change orders here. They verify the signed token on the form and
queue a synthetic owner button tap, which goes through exactly the same pipeline path (and the
same per-order lock and version check) as a tap on the owner's WhatsApp card.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from thokdesk.app.approvals import canonical
from thokdesk.app.pipeline import entry_event, entry_payload
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import KILL_SWITCH_SUBJECT, require_owner
from thokdesk.app.views import order_card, pending_negotiation
from thokdesk.app.web import get_runtime, templates
from thokdesk.app.worker import Job
from thokdesk.channels.buttons import sign_button, verify_button
from thokdesk.domain.enums import InputKind, OrderStatus
from thokdesk.domain.messages import InboundMessage
from thokdesk.domain.orders import Order

log = logging.getLogger(__name__)
router = APIRouter(tags=["owner"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]

_ROUTE_ACTIONS = {"approve": {"approve", "offer_ok"}, "reject": {"reject", "offer_no"}}
_WAIT_FOR_WORKER_S = 3.0


def _queue(runtime: Runtime) -> list[Order]:
    store = runtime.store
    waiting = store.list_orders(OrderStatus.AWAITING_OWNER_APPROVAL)
    held = store.list_orders(OrderStatus.HELD)
    pricing = [
        o
        for o in store.list_orders(OrderStatus.AWAITING_CUSTOMER_CONFIRMATION)
        if pending_negotiation(o) is not None
    ]
    return sorted([*waiting, *held, *pricing], key=lambda o: o.updated_at, reverse=True)


def _blocked_outbound(runtime: Runtime, limit: int = 8) -> list[dict[str, Any]]:
    blocked = []
    for entry in reversed(runtime.store.audit_log(None)):
        payload = entry_payload(entry)
        if entry_event(entry) == "outbound" and payload.get("released") is False:
            blocked.append(
                {
                    "order_id": entry.get("order_id"),
                    "text": payload.get("text"),
                    "reasons": payload.get("reason_codes", []),
                    "violations": payload.get("violations", []),
                }
            )
            if len(blocked) >= limit:
                break
    return blocked


@router.get("/owner", response_class=HTMLResponse)
async def dashboard(request: Request, runtime: RuntimeDep) -> HTMLResponse:
    """The approval queue (orders awaiting approval, credit holds, price requests)."""
    secret = runtime.pipeline.secret

    def build() -> dict[str, Any]:
        queue = [order_card(o, runtime.world, secret) for o in _queue(runtime)]
        recent = [
            order_card(o, runtime.world, secret) for o in runtime.store.list_orders(None, limit=30)
        ]
        return {"queue": queue, "recent": recent, "blocked": _blocked_outbound(runtime)}

    data = await run_in_threadpool(build)
    kill = runtime.pipeline.kill_switch
    data.update(
        {
            "distributor": runtime.world.distributor_name,
            "kill_switch": kill,
            "kill_token": sign_button(KILL_SWITCH_SUBJECT, 0, "off" if kill else "on", secret),
            "failures": list(runtime.failures),
            "whatsapp": runtime.whatsapp is not None,
            "mode": runtime.settings.thokdesk_provider_mode,
            "ready": runtime.ready,
            "warmup_error": runtime.warmup_error,
        }
    )
    return templates.TemplateResponse(request, "owner.html", data)


@router.get("/owner/orders/{order_id}", response_class=HTMLResponse)
async def order_detail(request: Request, order_id: str, runtime: RuntimeDep) -> HTMLResponse:
    """One order: lines, reasons, negotiation, the raw JSON and its audit trail."""
    order = await run_in_threadpool(runtime.store.get_order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="No such order")
    audit = await run_in_threadpool(runtime.store.audit_log, order_id)
    return templates.TemplateResponse(
        request,
        "order.html",
        {
            "card": order_card(order, runtime.world, runtime.pipeline.secret),
            "order_json": json.dumps(order.model_dump(mode="json"), indent=2, ensure_ascii=False),
            "audit": [
                {
                    "event": entry_event(e),
                    "at": e.get("created_at") or e.get("ts") or "",
                    "payload": json.dumps(entry_payload(e), ensure_ascii=False)[:600],
                }
                for e in audit
            ],
        },
    )


@router.post("/owner/orders/{order_id}/{decision}")
async def decide_order(
    order_id: str, decision: str, token: Annotated[str, Form()], runtime: RuntimeDep
) -> RedirectResponse:
    """Approve or reject from the dashboard (``decision`` is ``approve`` or ``reject``)."""
    tap = verify_button(token, runtime.pipeline.secret)
    allowed = _ROUTE_ACTIONS.get(decision, set())
    if tap is None or tap.order_id != order_id or canonical(tap.action) not in allowed:
        raise HTTPException(status_code=403, detail="Invalid or stale approval token")
    message = InboundMessage(
        message_id=f"dash-{uuid.uuid4().hex}",
        channel="dashboard",
        sender_id=runtime.owner_id,
        received_at=datetime.now(tz=UTC),
        kind=InputKind.BUTTON,
        text=decision.title(),
        button_payload=token,
    )
    runtime.worker.submit(Job(key=runtime.owner_id, message=message))
    await asyncio.to_thread(runtime.worker.wait_idle, _WAIT_FOR_WORKER_S)
    return RedirectResponse(f"/owner/orders/{order_id}", status_code=303)


@router.post("/owner/kill-switch")
async def toggle_kill_switch(
    token: Annotated[str, Form()], runtime: RuntimeDep
) -> RedirectResponse:
    """Turn the kill switch on or off (the token says which, and is signed)."""
    tap = verify_button(token, runtime.pipeline.secret)
    if tap is None or tap.order_id != KILL_SWITCH_SUBJECT or tap.action not in ("on", "off"):
        raise HTTPException(status_code=403, detail="Invalid kill-switch token")
    await run_in_threadpool(runtime.pipeline.set_kill_switch, tap.action == "on", actor="dashboard")
    return RedirectResponse("/owner", status_code=303)


@router.get("/orders/{order_id}.json")
async def order_json(order_id: str, runtime: RuntimeDep) -> JSONResponse:
    """The stored order as JSON (the final machine-readable output)."""
    order = await run_in_threadpool(runtime.store.get_order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="No such order")
    return JSONResponse(order.model_dump(mode="json"))

"""JSON API, owner side: the approval queue, decisions, kill switch, stats and live events.

Decisions do not change orders here. Like the dashboard, a decision becomes a synthetic owner
button tap signed for the exact order version the caller saw, queued through the same pipeline
path as a WhatsApp tap. A decision on an older version is refused with 409.

POST bodies are JSON. A browser can only send a cross-site JSON POST after a CORS preflight,
so only origins listed in ``CORS_ALLOW_ORIGINS`` can reach these routes from a page.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from thokdesk.app.api_views import order_detail, order_summary
from thokdesk.app.owner_edit import LineChange, NewLine, OwnerEditError, owner_edit
from thokdesk.app.queries import approval_queue, blocked_outbound, business_stats
from thokdesk.app.routes_api import audit_view
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.storefronts import filter_orders_by_storefront, storefront_param
from thokdesk.app.views import order_actions
from thokdesk.app.web import get_runtime
from thokdesk.app.worker import Job
from thokdesk.domain.enums import InputKind, UnitKind
from thokdesk.domain.messages import InboundMessage

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
WAIT_FOR_WORKER_S = 5.0
EVENT_POLL_S = 1.0
EVENT_HEARTBEAT_S = 15.0


class DecisionBody(BaseModel):
    """An owner decision on one order version."""

    decision: Literal["approve", "reject"]
    version: int = Field(ge=1, description="The order version the owner looked at")
    target: Literal["order", "price"] | None = Field(
        default=None,
        description="'price' for a pending price request, 'order' for the order or hold; "
        "default: the only one available",
    )


class LineChangeBody(BaseModel):
    """Change one line: product, unit, quantity, or remove it."""

    line_no: int = Field(ge=1)
    sku_id: str | None = None
    unit: UnitKind | None = None
    qty: Decimal | None = Field(default=None, gt=0, le=100000)
    remove: bool = False


class NewLineBody(BaseModel):
    """A line to add."""

    sku_id: str
    unit: UnitKind
    qty: Decimal = Field(gt=0, le=100000)


class EditBody(BaseModel):
    """Owner edits on one order version."""

    version: int = Field(ge=1)
    changes: list[LineChangeBody] = Field(default_factory=list, max_length=100)
    add: list[NewLineBody] = Field(default_factory=list, max_length=100)
    note: str | None = Field(default=None, max_length=300)


class KillSwitchBody(BaseModel):
    """Turn customer-facing messages off (``on``: true) or back on."""

    on: bool


@router.get("/queue")
async def queue(
    runtime: RuntimeDep,
    storefront: Annotated[str | None, Query(description="A storefront key")] = None,
) -> dict[str, Any]:
    """Everything waiting for the owner, newest first, each with its available actions. With
    ``storefront``, only the orders that belong to it."""
    front = storefront_param(storefront)

    def build() -> dict[str, Any]:
        items = []
        orders = approval_queue(runtime)
        if front is not None:
            orders = filter_orders_by_storefront(orders, front.key, runtime.world, runtime.store)
        recorded = runtime.store.order_storefronts([o.order_id for o in orders])
        for order in orders:
            row = order_summary(order, runtime.world, recorded.get(order.order_id))
            row["actions"] = [
                {"decision": a["route"], "target": a["target"], "label": a["label"]}
                for a in order_actions(order, runtime.pipeline.secret)
            ]
            items.append(row)
        return {"total": len(items), "items": items}

    return await run_in_threadpool(build)


@router.post("/orders/{order_id}/decision")
async def decide(order_id: str, body: DecisionBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Approve or reject an order, a credit hold or a price request on ``body.version``.

    409 if the order moved on since that version; 422 if no such action is open on it.
    Returns the order after the worker has handled the tap (or as it is after a short wait).
    """
    order = await run_in_threadpool(runtime.store.get_order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="No such order")
    if order.version != body.version:
        raise HTTPException(
            status_code=409,
            detail=f"Order changed: you saw version {body.version}, it is now {order.version}",
        )
    actions = [
        a
        for a in order_actions(order, runtime.pipeline.secret)
        if a["route"] == body.decision and (body.target is None or a["target"] == body.target)
    ]
    if not actions:
        raise HTTPException(status_code=422, detail="That decision is not open on this order")
    if len(actions) > 1:
        raise HTTPException(
            status_code=422, detail="Both a price request and the order are open: set target"
        )
    message = InboundMessage(
        message_id=f"api-{uuid.uuid4().hex}",
        channel="dashboard",
        sender_id=runtime.owner_id,
        received_at=datetime.now(tz=UTC),
        kind=InputKind.BUTTON,
        text=body.decision.title(),
        button_payload=actions[0]["token"],
    )
    runtime.worker.submit(Job(key=runtime.owner_id, message=message))
    settled = await asyncio.to_thread(runtime.worker.wait_idle, WAIT_FOR_WORKER_S)
    after = await run_in_threadpool(runtime.store.get_order, order_id)
    assert after is not None
    return {
        "settled": settled,
        "previous_status": order.status.value,
        **order_detail(after, runtime.world, runtime.pipeline.secret),
    }


@router.post("/orders/{order_id}/edit")
async def edit_order(order_id: str, body: EditBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Change, remove or add lines before approving. The order is decided again and the shop
    gets a new read-back to confirm; it then comes back to the queue. 409 on a stale version."""
    try:
        outcome = await run_in_threadpool(
            lambda: owner_edit(
                runtime.pipeline,
                order_id,
                version=body.version,
                changes=[LineChange(**c.model_dump()) for c in body.changes],
                additions=[NewLine(**a.model_dump()) for a in body.add],
                note=body.note,
                actor="api",
            )
        )
    except OwnerEditError as err:
        raise HTTPException(status_code=err.status, detail=str(err)) from err
    return {
        "messages": [
            {"released": r.released, "kind": r.message.kind, "to": r.message.to}
            for r in outcome.results
        ],
        **order_detail(outcome.order, runtime.world, runtime.pipeline.secret),
    }


@router.post("/kill-switch")
async def kill_switch(body: KillSwitchBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Stop (``on``: true) or resume every customer-facing message. Audited."""
    await run_in_threadpool(runtime.pipeline.set_kill_switch, body.on, actor="api")
    return {"kill_switch": runtime.pipeline.kill_switch}


@router.get("/outbound/blocked")
async def blocked(
    runtime: RuntimeDep, limit: Annotated[int, Query(ge=1, le=200)] = 20
) -> dict[str, Any]:
    """Outgoing messages the gate stopped (commitment checker, guard or kill switch)."""
    items = await run_in_threadpool(blocked_outbound, runtime, limit)
    return {"total": len(items), "items": items}


@router.get("/stats")
async def stats(
    runtime: RuntimeDep,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    storefront: Annotated[str | None, Query(description="A storefront key")] = None,
) -> dict[str, Any]:
    """Owner KPIs for the last ``days`` days: volume, value, coverage, negotiation, mix, tops.
    With ``storefront``, the order figures cover the orders that belong to it."""
    front = storefront_param(storefront)
    return await run_in_threadpool(
        business_stats, runtime, days=days, storefront=front.key if front else None
    )


@router.get("/audit")
async def audit(
    runtime: RuntimeDep,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    event: Annotated[str | None, Query(description="One event or a comma list")] = None,
    order_id: str | None = None,
) -> dict[str, Any]:
    """Audit entries after ``after`` (poll with the returned ``next``)."""
    events = [e.strip() for e in event.split(",") if e.strip()] if event else None
    entries = await run_in_threadpool(
        lambda: runtime.store.audit_since(after, limit=limit, events=events, order_id=order_id)
    )
    items = audit_view(entries)
    return {"items": items, "next": items[-1]["seq"] if items else after}


def _sse(event: str, data: Any, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.get("/events")
async def events(
    request: Request,
    runtime: RuntimeDep,
    after: Annotated[int | None, Query(ge=0, description="Default: only new events")] = None,
    timeout: Annotated[float, Query(gt=0, le=3600, description="Stream lifetime, s")] = 300,
) -> StreamingResponse:
    """Server-sent events: every new audit entry as ``event: audit``, plus heartbeats.

    The stream ends after ``timeout`` seconds with ``event: bye``; clients reconnect with
    ``Last-Event-ID`` (or ``after``) to resume without gaps (``EventSource`` does this itself).
    """
    last_id = request.headers.get("last-event-id")
    if after is None and last_id and last_id.isdigit():
        after = int(last_id)
    start = after if after is not None else await run_in_threadpool(runtime.store.audit_head)

    async def stream() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        cursor = start
        idle = 0.0
        yield _sse("ready", {"after": cursor})
        while loop.time() < deadline and not await request.is_disconnected():
            entries = await run_in_threadpool(runtime.store.audit_since, cursor, limit=200)
            for item in audit_view(entries):
                cursor = item["seq"]
                yield _sse("audit", item, cursor)
            if entries:
                idle = 0.0
                continue
            await asyncio.sleep(EVENT_POLL_S)
            idle += EVENT_POLL_S
            if idle >= EVENT_HEARTBEAT_S:
                idle = 0.0
                yield ": heartbeat\n\n"
        yield _sse("bye", {"after": cursor})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

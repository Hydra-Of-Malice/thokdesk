"""Owner API for drafting, deciding and receiving warehouse purchase orders."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Self
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, model_validator

from thokdesk.app.api_views import money
from thokdesk.app.routes_api import MAX_PAGE, RuntimeDep, audit_view
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.domain.enums import OrderStatus
from thokdesk.replenishment import (
    DraftPurchaseOrder,
    POStateError,
    ReplenishmentPolicy,
    StockPosition,
    SupplierTerms,
    demand_from_orders,
    draft_purchase_order,
)

router = APIRouter(
    prefix="/api/v1/replenishment/drafts",
    tags=["replenishment"],
    dependencies=[Depends(require_owner)],
)


class DraftRequest(BaseModel):
    """Supplier terms for one PO, with an optional budget and approved short-filled order."""

    model_config = ConfigDict(extra="forbid")
    terms: list[SupplierTerms] = Field(min_length=1, max_length=1000)
    trigger_order_id: str | None = Field(default=None, min_length=1, max_length=64)
    cash_budget_paise: int | None = Field(default=None, strict=True, ge=0)

    @model_validator(mode="after")
    def _check_terms(self) -> Self:
        if len({term.supplier_id for term in self.terms}) != 1:
            raise ValueError("all terms must name the same supplier")
        if not self.terms[0].supplier_id.strip():
            raise ValueError("supplier_id is required")
        if len({term.sku_id for term in self.terms}) != len(self.terms):
            raise ValueError("only one set of terms per SKU is allowed")
        return self


class DecisionRequest(BaseModel):
    """An optional owner note to keep with the approval or rejection."""

    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=1000)


def _format_amounts(value: Any) -> Any:
    if isinstance(value, list):
        return [_format_amounts(item) for item in value]
    if isinstance(value, dict):
        return {
            key.removesuffix("_paise"): money(item)
            if key.endswith("_paise")
            else _format_amounts(item)
            for key, item in value.items()
        }
    return value


def _view(draft: DraftPurchaseOrder, received_at: datetime | None = None) -> dict[str, Any]:
    return _format_amounts(draft.model_dump(mode="json")) | {"received_at": received_at}


def _draft(runtime: Runtime, body: DraftRequest) -> dict[str, Any]:
    store = runtime.store
    trigger = None
    if body.trigger_order_id:
        trigger = store.get_order(body.trigger_order_id)
        if trigger is None:
            raise HTTPException(404, "No such trigger order")
        if trigger.status is not OrderStatus.APPROVED:
            raise HTTPException(409, "The trigger order must be approved")
    on_order = store.replenishment_on_order()
    world = runtime.world.model_copy(
        update={
            "stock": list(store.stock_snapshot().values()),
            "today": max(runtime.world.today, runtime.pipeline.now().date()),
        }
    )
    demand = demand_from_orders(
        store.list_orders(OrderStatus.APPROVED, limit=None),
        world.catalogue,
        histories=world.histories,
        end_on=world.today,
    )
    draft = draft_purchase_order(
        world,
        demand,
        {term.sku_id: term for term in body.terms},
        ReplenishmentPolicy(cash_budget_paise=body.cash_budget_paise),
        positions={
            sku_id: StockPosition(sku_id=sku_id, on_order_pieces=pieces)
            for sku_id, pieces in on_order.items()
        },
        trigger_order=trigger,
        po_draft_id=f"PO-{uuid4().hex}",
    )
    store.save_replenishment_draft(draft)
    return _view(draft)


@router.post("", status_code=201)
async def create_draft(body: DraftRequest, runtime: RuntimeDep) -> dict[str, Any]:
    """Forecast from approved sales and live stock, then persist the proposed PO."""
    return await run_in_threadpool(_draft, runtime, body)


@router.get("")
async def list_drafts(
    runtime: RuntimeDep,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """List saved drafts and their receipt timestamps, newest first."""
    items, total = await run_in_threadpool(runtime.store.list_replenishment_drafts, limit, offset)
    return {
        "items": [_view(*item) for item in items],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{draft_id}")
async def get_draft(draft_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Return a saved purchase order draft and its audit trail."""

    def build() -> dict[str, Any]:
        record = runtime.store.get_replenishment_draft(draft_id)
        if record is None:
            raise HTTPException(404, "No such purchase order draft")
        return _view(*record) | {"audit": audit_view(runtime.store.audit_log(draft_id))}

    return await run_in_threadpool(build)


async def _decide(
    draft_id: str, runtime: Runtime, body: DecisionRequest | None, *, approve: bool
) -> dict[str, Any]:
    try:
        draft = await run_in_threadpool(
            runtime.store.decide_replenishment_draft,
            draft_id,
            approve=approve,
            actor="owner",
            note=body.note if body else None,
        )
    except POStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    if draft is None:
        raise HTTPException(404, "No such purchase order draft")
    return _view(draft)


@router.post("/{draft_id}/approve")
async def approve_draft(
    draft_id: str, runtime: RuntimeDep, body: DecisionRequest | None = None
) -> dict[str, Any]:
    """Record owner approval of an orderable draft."""
    return await _decide(draft_id, runtime, body, approve=True)


@router.post("/{draft_id}/reject")
async def reject_draft(
    draft_id: str, runtime: RuntimeDep, body: DecisionRequest | None = None
) -> dict[str, Any]:
    """Record owner rejection of an undecided draft."""
    return await _decide(draft_id, runtime, body, approve=False)


@router.post("/{draft_id}/receive")
async def receive_draft(draft_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Receive all approved quantities into the warehouse exactly once."""
    try:
        receipt = await run_in_threadpool(
            runtime.store.receive_replenishment_draft, draft_id, actor="owner"
        )
    except POStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    if receipt is None:
        raise HTTPException(404, "No such purchase order draft")
    return _view(*receipt)

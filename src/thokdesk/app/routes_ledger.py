"""Owner API for dispatch, delivery, invoices, payments and payment claims."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from thokdesk.app.api_views import money, order_summary
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.web import get_runtime
from thokdesk.orders import InvalidTransition, StaleOrderVersion
from thokdesk.orders.ledger import (
    DISTRIBUTOR_STATE,
    LedgerConflict,
    Payment,
    PaymentClaim,
    Receipt,
    TaxInvoice,
)
from thokdesk.orders.stock import ReservationConflict

router = APIRouter(prefix="/api/v1", tags=["ledger"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


class FulfilmentBody(BaseModel, extra="forbid"):
    """Optional order-version precondition for a fulfilment action."""

    expected_version: Annotated[int, Field(strict=True, ge=1)] | None = None


class PaymentBody(Receipt):
    """Record a verified receipt for the given shop."""

    customer_id: Annotated[str, Field(min_length=1, max_length=64)]


class RejectClaimBody(BaseModel, extra="forbid"):
    """Optional owner note explaining the rejection."""

    note: Annotated[str, Field(max_length=1000)] | None = None


async def _mutate[T](operation: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    try:
        return await run_in_threadpool(operation, *args, **kwargs)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except (InvalidTransition, StaleOrderVersion, LedgerConflict, ReservationConflict) as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


def _invoice_view(invoice: TaxInvoice, *, detail: bool = False) -> dict[str, Any]:
    view = invoice.model_dump(
        mode="json",
        include={"invoice_id", "order_id", "customer_id", "issued_on", "due_on", "gst_state_code"},
    )
    view.update(
        status=invoice.status,
        total=money(invoice.amount_paise),
        paid=money(invoice.paid_paise),
        outstanding=money(invoice.outstanding_paise),
    )
    if detail:
        fields = ("taxable", "cgst", "sgst", "igst")
        view["distributor_state_code"] = DISTRIBUTOR_STATE if invoice.order_id else None
        view["lines"] = [
            {
                **line.model_dump(
                    mode="json",
                    exclude={f"{key}_paise" for key in (*fields, "unit_price", "total")},
                ),
                **{
                    key: money(getattr(line, f"{key}_paise"))
                    for key in (*fields, "unit_price", "total")
                },
            }
            for line in invoice.lines
        ]
        for key in fields:
            view[key] = (
                money(sum(getattr(line, f"{key}_paise") for line in invoice.lines))
                if invoice.lines
                else None
            )
    return view


def _payment_view(payment: Payment) -> dict[str, Any]:
    return {
        **payment.model_dump(mode="json", exclude={"amount_paise", "allocations"}),
        "amount": money(payment.amount_paise),
        "allocations": [
            {"invoice_id": invoice_id, "amount": money(amount)}
            for invoice_id, amount in payment.allocations.items()
        ],
        "unallocated": money(payment.amount_paise - sum(payment.allocations.values())),
    }


@router.post("/orders/{order_id}/dispatch")
async def dispatch(order_id: str, body: FulfilmentBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Dispatch an approved order, consume its reservation and notify the shop."""
    order = await _mutate(
        runtime.pipeline.dispatch, order_id, expected_version=body.expected_version
    )
    return order_summary(order, runtime.world)


@router.post("/orders/{order_id}/deliver")
async def deliver(order_id: str, body: FulfilmentBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Record delivery of a dispatched order."""
    order = await _mutate(
        runtime.pipeline.deliver, order_id, expected_version=body.expected_version
    )
    return order_summary(order, runtime.world)


@router.get("/invoices")
async def list_invoices(
    runtime: RuntimeDep,
    customer_id: str | None = None,
    status: Literal["open", "paid"] | None = None,
) -> dict[str, Any]:
    """List invoices and their balances, optionally for one shop or status."""
    rows = await run_in_threadpool(
        runtime.store.list_invoices, customer_id=customer_id, status=status
    )
    return {"items": [_invoice_view(row) for row in rows]}


@router.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Return an invoice, its GST breakdown and current balance."""
    invoice = await run_in_threadpool(runtime.store.get_invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="invoice not found")
    return _invoice_view(invoice, detail=True)


@router.post("/payments", status_code=201)
async def record_payment(body: PaymentBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Record and allocate an owner-verified payment."""
    if not any(c.customer_id == body.customer_id for c in runtime.world.customers):
        raise HTTPException(status_code=404, detail="customer not found")
    payment = await _mutate(runtime.store.record_payment, body.customer_id, body)
    return _payment_view(payment)


@router.get("/payments")
async def list_payments(runtime: RuntimeDep, customer_id: str | None = None) -> dict[str, Any]:
    """List payments and their invoice allocations, optionally for one shop."""
    rows = await run_in_threadpool(runtime.store.list_payments, customer_id)
    return {"items": [_payment_view(row) for row in rows]}


@router.get("/payment-claims")
async def list_claims(runtime: RuntimeDep) -> dict[str, Any]:
    """List shop payment claims and their review status."""
    rows = await run_in_threadpool(runtime.store.list_payment_claims)
    return {"items": rows}


@router.post("/payment-claims/{claim_id}/confirm")
async def confirm_claim(claim_id: str, body: Receipt, runtime: RuntimeDep) -> PaymentClaim:
    """Confirm a shop claim with owner-verified receipt details and post payment."""
    return await _mutate(runtime.store.confirm_payment_claim, claim_id, body)


@router.post("/payment-claims/{claim_id}/reject")
async def reject_claim(claim_id: str, body: RejectClaimBody, runtime: RuntimeDep) -> PaymentClaim:
    """Reject a shop claim without posting any payment."""
    return await _mutate(runtime.store.reject_payment_claim, claim_id, body.note)

"""Invoice calculation and transactional ledger operations used by Store."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import Connection, delete, func, insert, select, update

from thokdesk.domain import Catalogue, Customer, Invoice, Order, ReasonCode, UnitKind
from thokdesk.orders import audit
from thokdesk.orders.tables import invoices, payment_allocations, payment_claims, payments
from thokdesk.pricing.money import BASIS_POINTS, round_half_up_div

DISTRIBUTOR_STATE = "07"
InvoiceStatus = Literal["open", "paid", "void"]
ClaimStatus = Literal["pending", "confirmed", "rejected"]
_INVOICE_FIFO = (
    invoices.c.issued_on,
    invoices.c.issued_at.is_not(None),
    invoices.c.issued_at,
    invoices.c.invoice_id,
)


class LedgerConflict(ValueError):
    """The requested ledger change conflicts with a stored record."""


class TaxLine(BaseModel):
    """A snapshot of a filled line's product, price and GST split."""

    line_no: int
    sku_id: str
    description: str
    hsn: str
    unit: UnitKind
    quantity: int
    gst_bp: int
    unit_price_paise: int
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    total_paise: int


class TaxInvoice(Invoice):
    """A live ledger invoice, with GST lines when issued from an order."""

    order_id: str | None
    gst_state_code: str | None
    lines: list[TaxLine]
    voided: bool = False

    @property
    def outstanding_paise(self) -> int:
        """Balance collectible from the shop."""
        return 0 if self.voided else super().outstanding_paise

    @property
    def status(self) -> InvoiceStatus:
        """Current collection status."""
        if self.voided:
            return "void"
        return "open" if self.outstanding_paise else "paid"


class Receipt(BaseModel, extra="forbid"):
    """Owner-verified payment details, in paise and with a business date."""

    amount_paise: Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
    mode: Literal["cash", "upi", "cheque", "neft"]
    reference: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
        | None
    ) = None
    received_on: date


class Payment(Receipt):
    """A recorded receipt with its current allocations per invoice."""

    payment_id: str
    customer_id: str
    allocations: dict[str, int]


class PaymentClaim(BaseModel):
    """A shop's unverified payment message and its eventual owner decision."""

    claim_id: str
    message_id: str
    customer_id: str
    text: str
    received_at: datetime
    status: ClaimStatus
    payment_id: str | None = None
    decided_at: datetime | None = None
    note: str | None = None

    @field_validator("received_at", "decided_at")
    @classmethod
    def _timestamp_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _tax_lines(order: Order, customer: Customer, catalogue: Catalogue) -> list[TaxLine]:
    lines = []
    local = customer.gst_state_code == DISTRIBUTOR_STATE
    for line in order.lines:
        quote = line.quote
        if quote is None:
            continue
        sku = catalogue.get(quote.sku_id)
        gross = quote.line_total_paise
        tax = round_half_up_div(gross * sku.gst_bp, BASIS_POINTS + sku.gst_bp)
        cgst = tax // 2 if local else 0
        lines.append(
            TaxLine(
                line_no=line.line_no,
                sku_id=sku.sku_id,
                description=sku.name,
                hsn=sku.hsn,
                unit=quote.unit,
                quantity=quote.qty,
                gst_bp=sku.gst_bp,
                unit_price_paise=quote.unit_price_paise,
                taxable_paise=gross - tax,
                cgst_paise=cgst,
                sgst_paise=tax - cgst if local else 0,
                igst_paise=0 if local else tax,
                total_paise=gross,
            )
        )
    if not lines or sum(line.total_paise for line in lines) != order.subtotal_paise:
        raise LedgerConflict(f"order {order.order_id} has inconsistent quotes")
    return lines


def issue_invoice(
    conn: Connection,
    order: Order,
    customer: Customer,
    catalogue: Catalogue,
    today: date,
    at: datetime,
) -> None:
    """Issue the frozen approval invoice once and apply any credit on account."""
    if conn.scalar(select(invoices.c.invoice_id).where(invoices.c.order_id == order.order_id)):
        return
    if order.customer_id != customer.customer_id:
        raise LedgerConflict(f"invoice customer does not match order {order.order_id}")
    lines = _tax_lines(order, customer, catalogue)
    invoice_id = f"INV-{order.order_id}"
    conn.execute(
        insert(invoices).values(
            invoice_id=invoice_id,
            order_id=order.order_id,
            customer_id=customer.customer_id,
            issued_on=today,
            issued_at=order.updated_at,
            due_on=today + timedelta(days=customer.credit_days),
            amount_paise=order.subtotal_paise,
            gst_state_code=customer.gst_state_code,
            lines=[line.model_dump(mode="json") for line in lines],
        )
    )
    audit.append_entry(
        conn,
        "invoice_issued",
        {
            "invoice_id": invoice_id,
            "amount_paise": order.subtotal_paise,
        },
        order.order_id,
        at,
    )
    _allocate(conn, customer.customer_id, at)


def seed_invoices(conn: Connection, seed: Iterable[Invoice], at: datetime) -> None:
    """Import opening invoices, preserving their original paid balances on every restart."""
    existing = set(conn.scalars(select(invoices.c.invoice_id).where(invoices.c.order_id.is_(None))))
    rows = [
        dict(
            invoice_id=invoice.invoice_id,
            customer_id=invoice.customer_id,
            issued_on=invoice.issued_on,
            due_on=invoice.due_on,
            amount_paise=invoice.amount_paise,
            opening_paid_paise=invoice.paid_paise,
            lines=[],
        )
        for invoice in seed
        if invoice.invoice_id not in existing
    ]
    if rows:
        conn.execute(insert(invoices), rows)
        audit.append_entry(conn, "invoices_seeded", {"count": len(rows)}, None, at)
        for customer_id in sorted({row["customer_id"] for row in rows}):
            _allocate(conn, customer_id, at)


def void_invoice(conn: Connection, order: Order, at: datetime) -> None:
    """Void the cancelled order's invoice and put its payments back on account."""
    invoice_id = conn.scalar(
        select(invoices.c.invoice_id).where(invoices.c.order_id == order.order_id)
    )
    if invoice_id is None:
        return
    conn.execute(update(invoices).where(invoices.c.invoice_id == invoice_id).values(voided=at))
    conn.execute(delete(payment_allocations).where(payment_allocations.c.invoice_id == invoice_id))
    audit.append_entry(conn, "invoice_voided", {"invoice_id": invoice_id}, order.order_id, at)
    _allocate(conn, order.customer_id, at)


def read_invoices(
    conn: Connection,
    *,
    customer_id: str | None = None,
    status: InvoiceStatus | None = None,
    invoice_id: str | None = None,
) -> list[TaxInvoice]:
    """Read billed, paid and outstanding amounts in FIFO allocation order."""
    allocated = (
        select(
            payment_allocations.c.invoice_id,
            func.sum(payment_allocations.c.amount_paise).label("paid"),
        )
        .group_by(payment_allocations.c.invoice_id)
        .subquery()
    )
    paid = invoices.c.opening_paid_paise + func.coalesce(allocated.c.paid, 0)
    query = (
        select(invoices, paid.label("paid_paise"))
        .outerjoin(allocated, invoices.c.invoice_id == allocated.c.invoice_id)
        .order_by(*_INVOICE_FIFO)
    )
    if customer_id is not None:
        query = query.where(invoices.c.customer_id == customer_id)
    if invoice_id is not None:
        query = query.where(invoices.c.invoice_id == invoice_id)
    if status == "open":
        query = query.where(invoices.c.voided.is_(None), paid < invoices.c.amount_paise)
    elif status == "paid":
        query = query.where(invoices.c.voided.is_(None), paid >= invoices.c.amount_paise)
    elif status == "void":
        query = query.where(invoices.c.voided.is_not(None))
    return [
        TaxInvoice.model_validate({**row, "voided": row["voided"] is not None})
        for row in conn.execute(query).mappings()
    ]


def read_payments(conn: Connection, customer_id: str | None = None) -> list[Payment]:
    """Read recorded receipts with current allocations in receipt date order."""
    query = (
        select(
            payments,
            payment_allocations.c.invoice_id,
            payment_allocations.c.amount_paise.label("applied"),
        )
        .outerjoin(payment_allocations, payments.c.payment_id == payment_allocations.c.payment_id)
        .outerjoin(invoices, invoices.c.invoice_id == payment_allocations.c.invoice_id)
        .order_by(payments.c.received_on, payments.c.payment_id, *_INVOICE_FIFO)
    )
    if customer_id is not None:
        query = query.where(payments.c.customer_id == customer_id)
    result: dict[str, Payment] = {}
    for row in conn.execute(query):
        payment = result.get(row.payment_id)
        if payment is None:
            payment = result[row.payment_id] = Payment(
                payment_id=row.payment_id,
                customer_id=row.customer_id,
                amount_paise=row.amount_paise,
                mode=row.mode,
                reference=row.reference,
                received_on=row.received_on,
                allocations={},
            )
        if row.invoice_id is not None:
            payment.allocations[row.invoice_id] = row.applied
    return list(result.values())


def _allocate(conn: Connection, customer_id: str, at: datetime) -> list[Payment]:
    open_invoices = read_invoices(conn, customer_id=customer_id, status="open")
    receipts = read_payments(conn, customer_id)
    applied = []
    for payment in receipts:
        remaining = payment.amount_paise - sum(payment.allocations.values())
        if remaining == 0:
            continue
        for invoice in open_invoices:
            amount = min(remaining, invoice.outstanding_paise)
            if amount == 0:
                continue
            key = {"payment_id": payment.payment_id, "invoice_id": invoice.invoice_id}
            allocation = payment.allocations.get(invoice.invoice_id, 0)
            if allocation:
                conn.execute(
                    update(payment_allocations)
                    .where(
                        payment_allocations.c.payment_id == payment.payment_id,
                        payment_allocations.c.invoice_id == invoice.invoice_id,
                    )
                    .values(amount_paise=allocation + amount)
                )
            else:
                conn.execute(insert(payment_allocations).values(**key, amount_paise=amount))
            applied.append({**key, "amount_paise": amount})
            payment.allocations[invoice.invoice_id] = allocation + amount
            invoice.paid_paise += amount
            remaining -= amount
            if remaining == 0:
                break
    if applied:
        audit.append_entry(conn, "payments_allocated", {"allocations": applied}, None, at)
    return receipts


def record_payment(conn: Connection, customer_id: str, receipt: Receipt, at: datetime) -> Payment:
    """Post a receipt and allocate it oldest-issued-invoice first."""
    if receipt.reference is not None and conn.scalar(
        select(payments.c.payment_id).where(
            payments.c.customer_id == customer_id,
            payments.c.mode == receipt.mode,
            payments.c.reference == receipt.reference,
        )
    ):
        raise LedgerConflict("a payment with that reference and mode already exists for this shop")
    payment_id = f"PAY-{uuid4().hex}"
    values = {
        "payment_id": payment_id,
        "customer_id": customer_id,
        **receipt.model_dump(include=set(Receipt.model_fields)),
    }
    conn.execute(insert(payments).values(**values))
    audit.append_entry(conn, "payment_recorded", values, None, at)
    return next(p for p in _allocate(conn, customer_id, at) if p.payment_id == payment_id)


def record_claim(
    conn: Connection,
    customer_id: str,
    message_id: str,
    text: str,
    received_at: datetime,
    at: datetime,
) -> bool:
    """Record an unverified message once and return whether it is new."""
    if conn.scalar(
        select(payment_claims.c.claim_id).where(payment_claims.c.message_id == message_id)
    ):
        return False
    claim_id = f"CLM-{uuid4().hex}"
    conn.execute(
        insert(payment_claims).values(
            claim_id=claim_id,
            message_id=message_id,
            customer_id=customer_id,
            text=text,
            received_at=received_at.astimezone(UTC),
            status="pending",
        )
    )
    audit.append_entry(
        conn,
        "payment_claim",
        {
            "claim_id": claim_id,
            "customer_id": customer_id,
            "message_id": message_id,
            "reason": ReasonCode.PAYMENT_CLAIM_UNVERIFIED,
        },
        None,
        at,
    )
    return True


def read_claims(conn: Connection, *, claim_id: str | None = None) -> list[PaymentClaim]:
    """Read claims newest first, optionally by id."""
    query = select(payment_claims).order_by(
        payment_claims.c.received_at.desc(), payment_claims.c.claim_id
    )
    if claim_id is not None:
        query = query.where(payment_claims.c.claim_id == claim_id)
    return [PaymentClaim.model_validate(row) for row in conn.execute(query).mappings()]


def resolve_claim(
    conn: Connection,
    claim_id: str,
    at: datetime,
    *,
    receipt: Receipt | None = None,
    note: str | None = None,
) -> PaymentClaim:
    """Decide a pending claim, posting the verified receipt in the same transaction."""
    found = read_claims(conn, claim_id=claim_id)
    if not found:
        raise LookupError(f"payment claim {claim_id} not found")
    claim = found[0]
    if claim.status != "pending":
        raise LedgerConflict(f"payment claim {claim_id} is already {claim.status}")
    payment = record_payment(conn, claim.customer_id, receipt, at) if receipt else None
    changes = {
        "status": "confirmed" if payment else "rejected",
        "payment_id": payment.payment_id if payment else None,
        "decided_at": at,
        "note": note,
    }
    conn.execute(
        update(payment_claims).where(payment_claims.c.claim_id == claim_id).values(**changes)
    )
    audit.append_entry(
        conn,
        f"payment_claim_{changes['status']}",
        {
            "claim_id": claim_id,
            "customer_id": claim.customer_id,
            **changes,
        },
        None,
        at,
    )
    return claim.model_copy(update=changes)

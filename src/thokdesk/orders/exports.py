"""Which invoices go into a billing export, and the record of every export batch.

An export picks approved-order invoices that are not void, optionally within an issue-date range
and for one shop. Unless ``include_exported`` is set, it skips invoices already exported to the
same target, so a clerk can export every day without importing anything twice. Choosing the
invoices, recording the batch and auditing ``invoices_exported`` happen in one transaction.
Empty exports record nothing.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import Connection, and_, func, insert, select

from thokdesk.orders import audit
from thokdesk.orders.ledger import TaxInvoice
from thokdesk.orders.tables import export_batch_invoices, export_batches, invoices

ExportTarget = Literal["tally", "csv"]
TARGETS: tuple[ExportTarget, ...] = ("tally", "csv")


class ExportFilters(BaseModel, extra="forbid"):
    """What the clerk asked for. Dates are inclusive issue dates."""

    issued_from: date | None = None
    issued_to: date | None = None
    customer_id: str | None = None
    include_exported: bool = False


class ExportBatch(BaseModel):
    """The invoices of one export. ``batch_id`` is None when there was nothing to export."""

    batch_id: str | None
    target: ExportTarget
    created_at: datetime
    filters: ExportFilters
    invoices: list[TaxInvoice]
    previously_exported: list[str]

    @property
    def amount_paise(self) -> int:
        """Total billed value in the batch."""
        return sum(invoice.amount_paise for invoice in self.invoices)


def _exported_ids(target: ExportTarget) -> Any:
    return (
        select(export_batch_invoices.c.invoice_id)
        .join(export_batches, export_batches.c.batch_id == export_batch_invoices.c.batch_id)
        .where(export_batches.c.target == target)
    )


def _exportable() -> list[Any]:
    """Invoices from approved orders, with GST lines, that have not been voided."""
    return [invoices.c.order_id.is_not(None), invoices.c.voided.is_(None)]


def select_invoices(
    conn: Connection, target: ExportTarget, filters: ExportFilters
) -> tuple[list[TaxInvoice], set[str]]:
    """The invoices an export would contain, oldest first, and which were exported before.

    Only billed amounts are read; ``paid_paise`` is left at zero because exports never carry
    collection status.
    """
    conditions = _exportable()
    if filters.issued_from is not None:
        conditions.append(invoices.c.issued_on >= filters.issued_from)
    if filters.issued_to is not None:
        conditions.append(invoices.c.issued_on <= filters.issued_to)
    if filters.customer_id is not None:
        conditions.append(invoices.c.customer_id == filters.customer_id)
    exported = invoices.c.invoice_id.in_(_exported_ids(target))
    if not filters.include_exported:
        conditions.append(~exported)
    query = (
        select(invoices, exported.label("was_exported"))
        .where(and_(*conditions))
        .order_by(
            invoices.c.issued_on,
            invoices.c.issued_at.is_not(None),
            invoices.c.issued_at,
            invoices.c.invoice_id,
        )
    )
    rows = list(conn.execute(query).mappings())
    found = [TaxInvoice.model_validate({**row, "paid_paise": 0, "voided": False}) for row in rows]
    return found, {row["invoice_id"] for row in rows if row["was_exported"]}


def record_export(
    conn: Connection, target: ExportTarget, filters: ExportFilters, at: datetime
) -> ExportBatch:
    """Choose the invoices, then record and audit the batch when there are any."""
    chosen, earlier = select_invoices(conn, target, filters)
    batch = ExportBatch(
        batch_id=f"EXP-{at:%Y%m%d}-{uuid4().hex[:10]}" if chosen else None,
        target=target,
        created_at=at,
        filters=filters,
        invoices=chosen,
        previously_exported=sorted(earlier),
    )
    if batch.batch_id is None:
        return batch
    filter_json = filters.model_dump(mode="json")
    conn.execute(
        insert(export_batches).values(
            batch_id=batch.batch_id,
            target=target,
            created_at=at,
            filters=audit.canonical_json(filter_json),
            invoice_count=len(chosen),
            amount_paise=batch.amount_paise,
        )
    )
    conn.execute(
        insert(export_batch_invoices),
        [{"batch_id": batch.batch_id, "invoice_id": i.invoice_id} for i in chosen],
    )
    audit.append_entry(
        conn,
        "invoices_exported",
        {
            "batch_id": batch.batch_id,
            "target": target,
            "filters": filter_json,
            "count": len(chosen),
            "amount_paise": batch.amount_paise,
            "invoice_ids": [i.invoice_id for i in chosen],
            "previously_exported": batch.previously_exported,
        },
        None,
        at,
    )
    return batch


def _as_utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def read_status(conn: Connection, *, limit: int = 10) -> dict[str, Any]:
    """Recent batches (newest first), invoices not yet exported per target, and exported
    invoices voided since, which the clerk must cancel in the billing software by hand."""
    batches = [
        {
            **row,
            "filters": json.loads(row["filters"]),
            # SQLite hands back naive datetimes; they were stored as UTC.
            "created_at": _as_utc(row["created_at"]),
        }
        for row in conn.execute(
            select(export_batches)
            .order_by(export_batches.c.created_at.desc(), export_batches.c.batch_id.desc())
            .limit(limit)
        ).mappings()
    ]
    pending = {
        target: conn.scalar(
            select(func.count())
            .select_from(invoices)
            .where(*_exportable(), invoices.c.invoice_id.not_in(_exported_ids(target)))
        )
        for target in TARGETS
    }
    voided = [
        dict(row)
        for row in conn.execute(
            select(
                export_batches.c.target,
                export_batch_invoices.c.invoice_id,
                func.min(export_batch_invoices.c.batch_id).label("batch_id"),
            )
            .join(export_batches, export_batches.c.batch_id == export_batch_invoices.c.batch_id)
            .join(invoices, invoices.c.invoice_id == export_batch_invoices.c.invoice_id)
            .where(invoices.c.voided.is_not(None))
            .group_by(export_batches.c.target, export_batch_invoices.c.invoice_id)
            .order_by(export_batch_invoices.c.invoice_id, export_batches.c.target)
        ).mappings()
    ]
    return {"batches": batches, "pending": pending, "voided_after_export": voided}

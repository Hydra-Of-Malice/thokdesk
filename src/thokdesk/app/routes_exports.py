"""Owner API that exports approved GST invoices to billing software (Tally Prime, Marg, Excel).

A voucher or CSV download records an export batch and audits ``invoices_exported``. By default it
leaves out invoices already exported to the same format, so the clerk can export daily and never
import an invoice twice. The masters file (shops, items, ledgers) records nothing.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.api_views import money
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.web import get_runtime
from thokdesk.config import Settings
from thokdesk.exports import TallyLedgers, invoices_csv, masters_xml, vouchers_xml
from thokdesk.orders.exports import ExportBatch, ExportFilters, ExportTarget

router = APIRouter(
    prefix="/api/v1/exports", tags=["exports"], dependencies=[Depends(require_owner)]
)
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]

XML = "application/xml"
CSV = "text/csv; charset=utf-8"


def _filters(
    runtime: RuntimeDep,
    issued_from: Annotated[date | None, Query(alias="from", description="first issue date")] = None,
    issued_to: Annotated[date | None, Query(alias="to", description="last issue date")] = None,
    customer_id: Annotated[str | None, Query(max_length=64)] = None,
    include_exported: bool = False,
) -> ExportFilters:
    if issued_from and issued_to and issued_from > issued_to:
        raise HTTPException(status_code=422, detail="'from' must not be after 'to'")
    if customer_id is not None and not any(
        c.customer_id == customer_id for c in runtime.world.customers
    ):
        raise HTTPException(status_code=404, detail="customer not found")
    return ExportFilters(
        issued_from=issued_from,
        issued_to=issued_to,
        customer_id=customer_id,
        include_exported=include_exported,
    )


FiltersDep = Annotated[ExportFilters, Depends(_filters)]


def tally_ledgers(settings: Settings) -> TallyLedgers:
    """The Tally ledger names configured for this distributor."""
    return TallyLedgers(
        sales=settings.tally_sales_ledger,
        cgst=settings.tally_cgst_ledger,
        sgst=settings.tally_sgst_ledger,
        igst=settings.tally_igst_ledger,
        round_off=settings.tally_round_off_ledger,
        party_group=settings.tally_party_group,
    )


def _download(body: bytes, media_type: str, filename: str, batch: ExportBatch) -> Response:
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Count": str(len(batch.invoices)),
        "X-Export-Amount-Paise": str(batch.amount_paise),
        "Cache-Control": "no-store",
    }
    if batch.batch_id:
        headers["X-Export-Batch"] = batch.batch_id
    return Response(content=body, media_type=media_type, headers=headers)


def _name(batch: ExportBatch, extension: str) -> str:
    stamp = batch.batch_id or f"empty-{batch.created_at:%Y%m%d}"
    return f"thokdesk-{batch.target}-{stamp}.{extension}"


async def _export(runtime: Runtime, target: ExportTarget, filters: ExportFilters) -> ExportBatch:
    return await run_in_threadpool(runtime.store.export_invoices, target, filters)


@router.get("/tally.xml", response_class=Response)
async def tally_vouchers(runtime: RuntimeDep, filters: FiltersDep) -> Response:
    """Sales vouchers for Tally Prime (Gateway of Tally > Import > Transactions)."""
    batch = await _export(runtime, "tally", filters)
    world = runtime.world
    body = vouchers_xml(
        batch.invoices,
        {c.customer_id: c for c in world.customers},
        world.catalogue,
        ledgers=tally_ledgers(runtime.settings),
        company=runtime.settings.tally_company or None,
    )
    return _download(body, XML, _name(batch, "xml"), batch)


@router.get("/invoices.csv", response_class=Response)
async def invoice_lines_csv(runtime: RuntimeDep, filters: FiltersDep) -> Response:
    """One row per invoice line with GSTIN, HSN, taxable value and tax, for Marg, Busy or Excel."""
    batch = await _export(runtime, "csv", filters)
    world = runtime.world
    body = invoices_csv(
        batch.invoices, {c.customer_id: c for c in world.customers}, world.catalogue
    )
    return _download(body, CSV, _name(batch, "csv"), batch)


@router.get("/tally-masters.xml", response_class=Response)
async def tally_masters(runtime: RuntimeDep) -> Response:
    """Shops, stock items, units and GST ledgers, to import once into a fresh Tally company."""
    world = runtime.world
    body = masters_xml(
        world.customers,
        world.catalogue,
        ledgers=tally_ledgers(runtime.settings),
        company=runtime.settings.tally_company or None,
    )
    return Response(
        content=body,
        media_type=XML,
        headers={
            "Content-Disposition": 'attachment; filename="thokdesk-tally-masters.xml"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/batches")
async def export_batches(
    runtime: RuntimeDep, limit: Annotated[int, Query(ge=1, le=100)] = 10
) -> dict[str, Any]:
    """Recent exports, invoices not yet exported per format, and exported invoices voided since."""
    status = await run_in_threadpool(runtime.store.export_status, limit=limit)
    status["batches"] = [
        {
            **{k: v for k, v in row.items() if k != "amount_paise"},
            "amount": money(row["amount_paise"]),
        }
        for row in status["batches"]
    ]
    return status

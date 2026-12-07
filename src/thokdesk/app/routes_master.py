"""JSON API for owner-maintained master data: register and edit shops, teach shop phrases and
adjust stock. Every change is audited."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator

from thokdesk.app.api_views import customer_summary, stock_view
from thokdesk.app.master_data import MasterDataError
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.web import get_runtime
from thokdesk.domain.enums import CustomerTier, Language, SenderTier

router = APIRouter(prefix="/api/v1", tags=["master data"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
_MAX_PAISE = 10**12
_GSTIN = r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"


class NewCustomer(BaseModel):
    """A shop to register. ``wa_id`` is the WhatsApp number with country code, digits only."""

    shop_name: str = Field(min_length=1, max_length=120)
    wa_id: str = Field(pattern=r"^\d{8,15}$")
    area: str = Field(min_length=1, max_length=80)
    contact_name: str | None = Field(default=None, max_length=80)
    tier: CustomerTier = CustomerTier.RETAILER
    preferred_language: Language = Language.HINGLISH
    price_list_id: str | None = None
    credit_limit_paise: int = Field(default=0, ge=0, le=_MAX_PAISE)
    credit_days: int = Field(default=0, ge=0, le=180)
    gst_state_code: str = Field(default="07", pattern=r"^\d{2}$")
    gstin: str | None = Field(default=None, pattern=_GSTIN)


class CustomerChanges(BaseModel):
    """Fields to change on a shop; omitted fields stay as they are."""

    shop_name: str | None = Field(default=None, min_length=1, max_length=120)
    wa_id: str | None = Field(default=None, pattern=r"^\d{8,15}$")
    area: str | None = Field(default=None, min_length=1, max_length=80)
    contact_name: str | None = Field(default=None, max_length=80)
    tier: CustomerTier | None = None
    preferred_language: Language | None = None
    price_list_id: str | None = None
    credit_limit_paise: int | None = Field(default=None, ge=0, le=_MAX_PAISE)
    credit_days: int | None = Field(default=None, ge=0, le=180)
    sender_tier: SenderTier | None = None
    gst_state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    gstin: str | None = Field(default=None, pattern=_GSTIN)


class AliasBody(BaseModel):
    """A phrase this shop uses for one SKU."""

    phrase: str = Field(min_length=1, max_length=80)
    sku_id: str


class StockAdjustment(BaseModel):
    """Change on-hand pieces by ``delta_pieces`` or set them to ``set_on_hand``."""

    delta_pieces: int | None = Field(default=None, ge=-(10**7), le=10**7)
    set_on_hand: int | None = Field(default=None, ge=0, le=10**8)
    reason: str = Field(min_length=3, max_length=200)

    @model_validator(mode="after")
    def _exactly_one(self) -> StockAdjustment:
        if (self.delta_pieces is None) == (self.set_on_hand is None):
            raise ValueError("give exactly one of delta_pieces or set_on_hand")
        return self


def _bad(err: MasterDataError) -> HTTPException:
    message = str(err)
    code = 404 if message.startswith("no customer") else 422
    return HTTPException(status_code=code, detail=message)


@router.post("/customers", status_code=201)
async def create_customer(body: NewCustomer, runtime: RuntimeDep) -> dict[str, Any]:
    """Register a shop; its next message is handled as a known customer."""
    try:
        customer = await run_in_threadpool(
            runtime.master.create_customer, body.model_dump(mode="json"), actor="api"
        )
    except MasterDataError as err:
        raise _bad(err) from err
    return customer_summary(customer)


@router.patch("/customers/{customer_id}")
async def update_customer(
    customer_id: str, body: CustomerChanges, runtime: RuntimeDep
) -> dict[str, Any]:
    """Edit a shop: name, number, area, language, price list, credit terms, or block it
    (``sender_tier``: ``blocked``) and unblock it (``known``)."""
    changes = body.model_dump(mode="json", exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to change")
    try:
        customer = await run_in_threadpool(
            runtime.master.update_customer, customer_id, changes, actor="api"
        )
    except MasterDataError as err:
        raise _bad(err) from err
    return customer_summary(customer)


@router.get("/customers/{customer_id}/aliases")
async def list_aliases(customer_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Phrases this shop uses for particular SKUs (seeded and taught)."""
    if not any(c.customer_id == customer_id for c in runtime.world.customers):
        raise HTTPException(status_code=404, detail="No such customer")
    skus = runtime.world.catalogue.by_id()
    aliases = runtime.world.history(customer_id).learned_aliases
    return {
        "items": [
            {
                "phrase": phrase,
                "sku_id": sku_id,
                "name": skus[sku_id].name if sku_id in skus else None,
            }
            for phrase, sku_id in sorted(aliases.items())
        ]
    }


@router.post("/customers/{customer_id}/aliases", status_code=201)
async def teach_alias(customer_id: str, body: AliasBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Teach a phrase; the matcher uses it from this shop's next message on."""
    try:
        phrase = await run_in_threadpool(
            runtime.master.teach_alias, customer_id, body.phrase, body.sku_id, actor="api"
        )
    except MasterDataError as err:
        raise _bad(err) from err
    return {"customer_id": customer_id, "phrase": phrase, "sku_id": body.sku_id}


@router.delete("/customers/{customer_id}/aliases")
async def forget_alias(customer_id: str, phrase: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Remove a phrase from this shop's list."""
    removed = await run_in_threadpool(runtime.master.forget_alias, customer_id, phrase, actor="api")
    if not removed:
        raise HTTPException(status_code=404, detail="No such phrase for this customer")
    return {"removed": True}


@router.post("/stock/{sku_id}/adjust")
async def adjust_stock(sku_id: str, body: StockAdjustment, runtime: RuntimeDep) -> dict[str, Any]:
    """Correct on-hand stock (count, damage, return). Cannot drop below reserved pieces."""
    if sku_id not in runtime.world.catalogue.by_id():
        raise HTTPException(status_code=404, detail="No such SKU")
    try:
        level = await run_in_threadpool(
            lambda: runtime.store.adjust_stock(
                sku_id,
                delta_pieces=body.delta_pieces,
                set_on_hand=body.set_on_hand,
                reason=body.reason,
                actor="api",
            )
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    return {"sku_id": sku_id, **stock_view(level)}

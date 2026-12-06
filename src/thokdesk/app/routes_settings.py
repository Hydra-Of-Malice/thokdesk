"""Owner API for pricing, order rules and customer credit terms."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.api_views import money
from thokdesk.app.master_data import MasterDataError
from thokdesk.app.owner_settings import CreditSettings, PricingSettings, RulesSettings
from thokdesk.app.routes_api import RuntimeDep
from thokdesk.app.security import require_owner
from thokdesk.rules.policy import RulesPolicy

router = APIRouter(prefix="/api/v1", tags=["settings"], dependencies=[Depends(require_owner)])


def _pricing_view(settings: PricingSettings) -> dict[str, Any]:
    fields = settings.model_dump(mode="json", exclude={"mov_paise_by_tier"})
    fields["mov_by_tier"] = {
        tier.value: money(paise) for tier, paise in settings.mov_paise_by_tier.items()
    }
    return fields


@router.get("/settings/pricing-policy")
async def get_pricing_policy(runtime: RuntimeDep) -> dict[str, Any]:
    """Read the public fields of the effective pricing policy."""
    return _pricing_view(PricingSettings.from_policy(runtime.world.price_book.policy))


@router.put("/settings/pricing-policy")
async def update_pricing_policy(body: PricingSettings, runtime: RuntimeDep) -> dict[str, Any]:
    """Save the supplied pricing fields and return the effective policy."""
    settings = await run_in_threadpool(runtime.owner_settings.set_pricing, body)
    return _pricing_view(settings)


@router.get("/settings/rules-policy")
async def get_rules_policy(runtime: RuntimeDep) -> RulesPolicy:
    """Read the effective rules thresholds."""
    return runtime.pipeline.rules_policy


@router.put("/settings/rules-policy")
async def update_rules_policy(body: RulesSettings, runtime: RuntimeDep) -> RulesSettings:
    """Save the supplied rules thresholds and return the effective policy."""
    return await run_in_threadpool(runtime.owner_settings.set_rules, body)


@router.put("/customers/{customer_id}/credit")
async def update_customer_credit(
    customer_id: str, body: CreditSettings, runtime: RuntimeDep
) -> dict[str, Any]:
    """Save a customer's credit limit and days (a master-data edit, audited as
    ``customer_updated`` with old and new values)."""
    try:
        customer = await run_in_threadpool(
            runtime.master.update_customer, customer_id, body.model_dump(), actor="api"
        )
    except MasterDataError as err:
        raise HTTPException(404, "No such customer") from err
    credit = CreditSettings.from_customer(customer)
    return {
        "customer_id": customer_id,
        "credit_limit": money(credit.credit_limit_paise),
        "credit_days": credit.credit_days,
    }

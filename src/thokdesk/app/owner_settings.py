"""Validate and persist owner-tunable policy, then publish it to the pipeline."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from thokdesk.app.pipeline import Pipeline
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import CustomerTier
from thokdesk.domain.pricing import PricingPolicy
from thokdesk.domain.world import World
from thokdesk.orders import Store
from thokdesk.rules.policy import RulesPolicy

_PRICING = "pricing_policy"
_RULES = "rules_policy"
Paise = Annotated[int, Field(strict=True, ge=0, le=100_000_000_000)]


class PricingSettings(BaseModel):
    """Editable pricing fields, with money inputs in integer paise."""

    model_config = ConfigDict(extra="forbid")
    agent_band_bp: int = Field(default=100, strict=True, ge=0, le=10_000)
    max_negotiation_rounds: int = Field(default=3, strict=True, ge=0, le=20)
    offer_validity_hours: int = Field(default=24, strict=True, ge=1, le=720)
    mov_paise_by_tier: dict[CustomerTier, Paise] = Field(default_factory=dict)

    @classmethod
    def from_policy(cls, policy: PricingPolicy) -> PricingSettings:
        """Read the allowlisted fields from the effective pricing policy."""
        return cls(
            agent_band_bp=policy.agent_band_bp,
            max_negotiation_rounds=policy.max_negotiation_rounds,
            offer_validity_hours=policy.offer_validity_hours,
            mov_paise_by_tier=policy.mov_paise_by_tier,
        )


class RulesSettings(RulesPolicy):
    """Request validation for the editable thresholds in RulesPolicy."""

    model_config = ConfigDict(extra="forbid", strict=True)


class CreditSettings(BaseModel):
    """Credit limit in integer paise and credit terms for a customer."""

    model_config = ConfigDict(extra="forbid")
    credit_limit_paise: Paise
    credit_days: int = Field(strict=True, ge=0, le=365)

    @classmethod
    def from_customer(cls, customer: Customer) -> CreditSettings:
        """Extract the credit terms without copying other customer data to the audit log."""
        return cls(credit_limit_paise=customer.credit_limit_paise, credit_days=customer.credit_days)


def _merge_pricing(base: dict, changes: dict) -> dict:
    merged = base | changes
    if "mov_paise_by_tier" in merged:
        merged["mov_paise_by_tier"] = base.get("mov_paise_by_tier", {}) | changes.get(
            "mov_paise_by_tier", {}
        )
    return merged


def _with_pricing(world: World, pricing: PricingSettings) -> World:
    policy = world.price_book.policy.model_copy(update=pricing.model_dump())
    return world.model_copy(
        update={"price_book": world.price_book.model_copy(update={"policy": policy})}
    )


class OwnerSettings:
    """Load saved overrides and serialize policy updates within this process."""

    def __init__(self, pipeline: Pipeline, store: Store) -> None:
        """Apply saved overrides over the pipeline's seed policies and customers."""
        self._pipeline = pipeline
        self._store = store
        self._lock = pipeline.policy_lock
        saved = store.settings_snapshot()
        world = pipeline.world
        self._seed_pricing = PricingSettings.from_policy(world.price_book.policy).model_dump(
            mode="json"
        )
        self._seed_rules = pipeline.rules_policy.model_dump(mode="json")
        if _PRICING in saved:
            pricing = _merge_pricing(self._seed_pricing, saved[_PRICING])
            world = _with_pricing(world, PricingSettings.model_validate(pricing))

        pipeline.refresh_policies(
            world, RulesSettings.model_validate(self._seed_rules | saved.get(_RULES, {}))
        )

    def set_pricing(self, update: PricingSettings) -> PricingSettings:
        """Merge supplied pricing fields and MOV tiers into the effective policy."""
        changes = update.model_dump(mode="json", exclude_unset=True)

        with self._lock:
            world = self._pipeline.world
            new = PricingSettings.model_validate(
                self._store.update_setting(
                    _PRICING, self._seed_pricing, changes, merge=_merge_pricing
                )
            )
            self._pipeline.refresh_policies(_with_pricing(world, new), self._pipeline.rules_policy)
            return new

    def set_rules(self, update: RulesSettings) -> RulesSettings:
        """Merge supplied rules thresholds into the effective policy."""
        changes = update.model_dump(mode="json", exclude_unset=True)
        with self._lock:
            new = RulesSettings.model_validate(
                self._store.update_setting(_RULES, self._seed_rules, changes)
            )
            self._pipeline.refresh_policies(self._pipeline.world, new)
            return new

"""Price book, quotes and negotiation records.

Cost and floor data (``SkuCost``) are secret: they live only inside ``thokdesk.pricing`` and must
never be passed to a language model or rendered in a message.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

from thokdesk.domain.enums import CustomerTier, PriceBand, PriceBasis, ReasonCode, UnitKind


class PriceListEntry(BaseModel):
    sku_id: str
    unit: UnitKind  # price is per one of this unit (usually CASE or PIECE)
    price_paise: int


class QuantitySlab(BaseModel):
    """Volume price: ordering at least ``min_qty`` of ``unit`` gets ``price_paise`` per unit."""

    sku_id: str
    unit: UnitKind
    min_qty: int
    price_paise: int


class PriceList(BaseModel):
    price_list_id: str
    name: str
    entries: list[PriceListEntry]
    slabs: list[QuantitySlab] = Field(default_factory=list)


class CustomerPriceOverride(BaseModel):
    """A negotiated standing rate for one shop and one SKU."""

    customer_id: str
    sku_id: str
    unit: UnitKind
    price_paise: int
    valid_until: date | None = None


class SkuCost(BaseModel):
    """SECRET. Landed cost and minimum margin; the floor is ``landed_cost * (1 + min_margin)``."""

    sku_id: str
    unit: UnitKind
    landed_cost_paise: int
    min_margin_bp: int = 150  # 1.5%


class MinimumOrderQty(BaseModel):
    """Below this quantity the line is still sold, but only at the standard (list) rate."""

    sku_id: str
    unit: UnitKind
    min_qty: int


class PricingPolicy(BaseModel):
    agent_band_bp: int = 100  # engine may concede up to 1% below the slab price, with a condition
    agent_conditions: list[str] = Field(
        default_factory=lambda: ["upi_on_delivery", "full_case_quantity"]
    )
    mov_paise_by_tier: dict[CustomerTier, int] = Field(
        default_factory=lambda: {
            CustomerTier.RETAILER: 300000,  # ₹3,000
            CustomerTier.WHOLESALER: 1000000,
            CustomerTier.MODERN_TRADE: 500000,
        }
    )
    offer_validity_hours: int = 24
    max_negotiation_rounds: int = 3


class PriceBook(BaseModel):
    price_lists: list[PriceList]
    overrides: list[CustomerPriceOverride] = Field(default_factory=list)
    moqs: list[MinimumOrderQty] = Field(default_factory=list)
    costs: list[SkuCost] = Field(default_factory=list)  # SECRET
    policy: PricingPolicy = Field(default_factory=PricingPolicy)


class LineQuote(BaseModel):
    """The price the engine applies to one order line."""

    sku_id: str
    unit: UnitKind
    qty: int  # in ``unit``
    unit_price_paise: int
    line_total_paise: int
    basis: PriceBasis
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    next_slab: QuantitySlab | None = None  # upsell hint: "order N more for a better rate"


class PriceAsk(BaseModel):
    """A buyer's request for a different price, e.g. "100 carton 116 lagao"."""

    customer_id: str
    sku_id: str
    unit: UnitKind
    qty: int
    asked_unit_price_paise: int
    raw_text: str
    round: int = 1


class Offer(BaseModel):
    """A price the business has committed to. Every ₹ figure in an outbound message must come
    from an Offer (or a LineQuote) whose signature verifies."""

    offer_id: str
    customer_id: str
    sku_id: str
    unit: UnitKind
    min_qty: int
    unit_price_paise: int
    valid_until: datetime
    conditions: list[str] = Field(default_factory=list)
    issued_by: str  # "engine" or "owner"
    signature: str = ""  # HMAC over the canonical fields; set by the pricing engine


class NegotiationOutcome(BaseModel):
    ask: PriceAsk
    band: PriceBand
    reference_price_paise: int  # the slab/customer price the ask was compared with
    counter_offer: Offer | None = None
    needs_owner: bool = False
    owner_recommendation_paise: int | None = None  # what the engine suggests the owner accept
    reason_codes: list[ReasonCode] = Field(default_factory=list)

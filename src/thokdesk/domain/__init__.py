"""Shared domain models (the contract every module codes against).

Rules that hold everywhere:

* Money is integer paise. Never floats.
* Resolved quantities are integer pieces; trade units convert through ``Sku.pieces_per``.
* Language models never choose a SKU id, a quantity or a price. They only propose text spans
  and phrase replies. Numbers come from deterministic code.
"""

from thokdesk.domain.catalogue import Catalogue, Sku, StockLevel
from thokdesk.domain.customers import (
    Customer,
    CustomerHistory,
    Invoice,
    LedgerSummary,
    PurchaseHistoryItem,
)
from thokdesk.domain.enums import (
    CustomerTier,
    InputKind,
    Intent,
    Language,
    LineStatus,
    MatchStatus,
    OrderAction,
    OrderStatus,
    PriceBand,
    PriceBasis,
    ReasonCode,
    Script,
    SenderTier,
    UnitKind,
)
from thokdesk.domain.messages import (
    Button,
    CommitmentViolation,
    GateResult,
    GuardVerdict,
    InboundMessage,
    InputKindSummary,
    MediaRef,
    OutboundMessage,
)
from thokdesk.domain.orders import (
    Clarification,
    Decision,
    ExtractionResult,
    MatchCandidate,
    MatchResult,
    Order,
    OrderLine,
    OrderLineDraft,
    QuantityMention,
)
from thokdesk.domain.pricing import (
    CustomerPriceOverride,
    LineQuote,
    MinimumOrderQty,
    NegotiationOutcome,
    Offer,
    PriceAsk,
    PriceBook,
    PriceList,
    PriceListEntry,
    PricingPolicy,
    QuantitySlab,
    SkuCost,
)
from thokdesk.domain.world import World

__all__ = [
    "Button",
    "Catalogue",
    "Clarification",
    "CommitmentViolation",
    "Customer",
    "CustomerHistory",
    "CustomerPriceOverride",
    "CustomerTier",
    "Decision",
    "ExtractionResult",
    "GateResult",
    "GuardVerdict",
    "InboundMessage",
    "InputKind",
    "InputKindSummary",
    "Intent",
    "Invoice",
    "Language",
    "LedgerSummary",
    "LineQuote",
    "LineStatus",
    "MatchCandidate",
    "MatchResult",
    "MatchStatus",
    "MediaRef",
    "MinimumOrderQty",
    "NegotiationOutcome",
    "Offer",
    "Order",
    "OrderAction",
    "OrderLine",
    "OrderLineDraft",
    "OrderStatus",
    "OutboundMessage",
    "PriceAsk",
    "PriceBand",
    "PriceBasis",
    "PriceBook",
    "PriceList",
    "PriceListEntry",
    "PricingPolicy",
    "PurchaseHistoryItem",
    "QuantityMention",
    "QuantitySlab",
    "ReasonCode",
    "Script",
    "SenderTier",
    "Sku",
    "SkuCost",
    "StockLevel",
    "UnitKind",
    "World",
]

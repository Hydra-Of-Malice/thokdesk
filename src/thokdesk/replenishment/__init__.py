"""Replenishment: an explainable pre-ordering assistant for the distributor's warehouse.

It turns secondary sales (approved retailer orders) into a suggested purchase order to the
company or super-stockist, with per-line reasons in English and Hindi. A person must approve
every PO, and nothing is ever sent automatically. See ``README.md`` in this package.
"""

from thokdesk.replenishment.classify import PatternStats, abc_classes, demand_pattern
from thokdesk.replenishment.codes import (
    AbcClass,
    ConfidenceLevel,
    DemandPattern,
    DemandSource,
    FindingAction,
    ForecastMethod,
    POStatus,
    PriceEventKind,
    ReplenishmentReason,
)
from thokdesk.replenishment.draft import demand_from_orders, draft_purchase_order
from thokdesk.replenishment.forecast import (
    DemandForecast,
    MethodFit,
    croston,
    forecast_history,
    sba,
    ses,
    tsb,
)
from thokdesk.replenishment.models import (
    CompanyAsk,
    Confidence,
    DemandHistory,
    DemandUplift,
    DraftPurchaseOrder,
    ForecastDetail,
    HeldLine,
    InvoiceLine,
    OrderMath,
    POQuestion,
    POStateError,
    PriceEvent,
    ReplenishmentPolicy,
    RuleFinding,
    StockPosition,
    SuggestedPOLine,
    SupplierTerms,
)
from thokdesk.replenishment.rules import check_inbound_invoice

__all__ = [
    "AbcClass",
    "CompanyAsk",
    "Confidence",
    "ConfidenceLevel",
    "DemandForecast",
    "DemandHistory",
    "DemandPattern",
    "DemandSource",
    "DemandUplift",
    "DraftPurchaseOrder",
    "FindingAction",
    "ForecastDetail",
    "ForecastMethod",
    "HeldLine",
    "InvoiceLine",
    "MethodFit",
    "OrderMath",
    "POQuestion",
    "POStateError",
    "POStatus",
    "PatternStats",
    "PriceEvent",
    "PriceEventKind",
    "ReplenishmentPolicy",
    "ReplenishmentReason",
    "RuleFinding",
    "StockPosition",
    "SuggestedPOLine",
    "SupplierTerms",
    "abc_classes",
    "check_inbound_invoice",
    "croston",
    "demand_from_orders",
    "demand_pattern",
    "draft_purchase_order",
    "forecast_history",
    "sba",
    "ses",
    "tsb",
]

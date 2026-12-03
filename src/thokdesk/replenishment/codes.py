"""Enumerations and machine-readable reason codes for the replenishment module.

All enums are ``StrEnum`` so they serialise to readable strings in JSON, logs and the database.
Reason codes map onto the hard rules R1-R9 in the research notes
(``inventory_replenishment.md`` section 5) plus a few explanation-only codes.
"""

from enum import StrEnum


class AbcClass(StrEnum):
    """Value class: A is the top ~80% of sales value, B the next ~15%, C the rest."""

    A = "A"
    B = "B"
    C = "C"


class DemandPattern(StrEnum):
    """Syntetos-Boylan-Croston demand class from ADI and CV² (cut-offs 1.32 and 0.49)."""

    SMOOTH = "smooth"
    ERRATIC = "erratic"
    INTERMITTENT = "intermittent"
    LUMPY = "lumpy"
    NO_DEMAND = "no_demand"  # no non-zero period in the history


class ForecastMethod(StrEnum):
    """Forecasting method used for a line."""

    SES = "ses"  # simple exponential smoothing
    CROSTON = "croston"
    SBA = "sba"  # Syntetos-Boylan approximation (bias-corrected Croston)
    TSB = "tsb"  # Teunter-Syntetos-Babai (decays when sales stop)
    NONE = "none"  # no demand at all: forecast is zero


class DemandSource(StrEnum):
    """Where a demand history came from."""

    ORDERS = "orders"  # dated, approved retailer orders (requested pieces)
    CUSTOMER_HISTORY = "customer_history"  # estimated from per-shop purchase summaries
    MANUAL = "manual"  # supplied directly by the caller


class PriceEventKind(StrEnum):
    """A confirmed price change announced by the company."""

    HIKE = "hike"
    CUT = "cut"
    MRP_CHANGE = "mrp_change"  # e.g. a GST-driven MRP revision


class POStatus(StrEnum):
    """Purchase-order lifecycle. Only ``DraftPurchaseOrder.approve`` reaches ``APPROVED``."""

    DRAFT = "draft"  # nothing to approve (no orderable lines)
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class ConfidenceLevel(StrEnum):
    """Coarse confidence band shown to the warehouse manager."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class FindingAction(StrEnum):
    """What a rule finding does to the quantity it is attached to."""

    NOTE = "note"  # explains an adjustment; the line stays in the PO
    HOLD_LINE = "hold_line"  # the whole line is held for a person
    HOLD_EXCESS = "hold_excess"  # part of a requested quantity is held


class ReplenishmentReason(StrEnum):
    """Why a line has its quantity, or why it was held. Rendered into English and Hindi."""

    # Explanation of the arithmetic
    ORDER_UP_TO = "order_up_to"
    MOQ_APPLIED = "moq_applied"
    BACKORDER_ADDED = "backorder_added"
    FESTIVAL_UPLIFT = "festival_uplift"
    DEMAND_STOPPED = "demand_stopped"

    # R1 never auto-send
    NEVER_AUTO_SEND = "never_auto_send"
    # R2 budget
    BUDGET_DEFERRED = "budget_deferred"
    # R3 max cover
    MAX_COVER_CAPPED = "max_cover_capped"
    SHELF_LIFE_CAPPED = "shelf_life_capped"
    CASE_EXCEEDS_CAP = "case_exceeds_cap"
    # R4 expiry-prone
    EXPIRY_PRONE = "expiry_prone"
    # R5 push detection
    PUSH_DETECTED = "push_detected"
    COMPANY_ASK_ABOVE_NEED = "company_ask_above_need"
    # R6 price events
    PRICE_HIKE_PREBUY = "price_hike_prebuy"
    PREBUY_BLOCKED = "prebuy_blocked"
    PRICE_DROP_PAUSE = "price_drop_pause"
    # R7 data quality
    LOW_HISTORY = "low_history"
    ESTIMATED_HISTORY = "estimated_history"
    MISSING_DATA = "missing_data"
    CASE_PACK_MISMATCH = "case_pack_mismatch"
    # R8 new or discontinued SKU
    NEW_SKU_TRIAL = "new_sku_trial"
    DISCONTINUED = "discontinued"
    # R9 inbound invoice mismatch
    INVOICE_PO_NOT_APPROVED = "invoice_po_not_approved"
    INVOICE_NOT_ON_PO = "invoice_not_on_po"
    INVOICE_SHORT_SUPPLY = "invoice_short_supply"
    INVOICE_OVER_SUPPLY = "invoice_over_supply"
    INVOICE_RATE_ABOVE_PO = "invoice_rate_above_po"
    INVOICE_SHORT_SHELF_LIFE = "invoice_short_shelf_life"

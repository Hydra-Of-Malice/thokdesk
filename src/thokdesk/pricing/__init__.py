"""Deterministic price engine and negotiation (pure Python).

The public API is ``PriceEngine`` (see ``docs/module-contracts.md``), its two exceptions,
``format_inr`` for rendering paise as Indian-grouped rupees, and ``apply_offer`` /
``offer_applied`` for putting a verified offer on an order line. Everything else is internal.
"""

from thokdesk.pricing.apply import apply_offer, offer_applied
from thokdesk.pricing.engine import PriceEngine
from thokdesk.pricing.errors import FloorViolationError, PricingError
from thokdesk.pricing.money import format_inr

__all__ = [
    "FloorViolationError",
    "PriceEngine",
    "PricingError",
    "apply_offer",
    "format_inr",
    "offer_applied",
]

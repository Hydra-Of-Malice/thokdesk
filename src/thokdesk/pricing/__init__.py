"""Deterministic price engine and negotiation (pure Python).

The public API is ``PriceEngine`` (see ``docs/module-contracts.md``), its two exceptions, and
``format_inr`` for rendering paise as Indian-grouped rupees. Everything else is internal.
"""

from thokdesk.pricing.engine import PriceEngine
from thokdesk.pricing.errors import FloorViolationError, PricingError
from thokdesk.pricing.money import format_inr

__all__ = ["FloorViolationError", "PriceEngine", "PricingError", "format_inr"]

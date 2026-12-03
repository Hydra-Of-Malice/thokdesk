"""Exceptions raised by the price engine.

Messages never contain the floor, the landed cost or the margin, because callers may log them or
show them to the owner's staff.
"""

from __future__ import annotations


class PricingError(ValueError):
    """The engine cannot price, approve or sign this request (bad input or a price-book gap)."""


class FloorViolationError(PricingError):
    """A price below the secret floor was requested without an explicit owner override."""

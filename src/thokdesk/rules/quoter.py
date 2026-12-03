"""The pricing interface the decision engine depends on.

``decide`` needs only two pricing calls. Typing the engine as this Protocol keeps the rules module
independent of the ``thokdesk.pricing`` implementation: ``pricing.PriceEngine`` satisfies it
structurally, and tests use a small stub.
"""

from __future__ import annotations

from typing import Protocol

from thokdesk.domain import Customer, LineQuote, ReasonCode, UnitKind


class Quoter(Protocol):
    """Anything that can price a line and check the minimum order value."""

    def quote_line(self, customer: Customer, sku_id: str, unit: UnitKind, qty: int) -> LineQuote:
        """Price ``qty`` of ``unit`` of ``sku_id`` for ``customer``."""
        ...

    def check_mov(self, customer: Customer, subtotal_paise: int) -> list[ReasonCode]:
        """``[ReasonCode.BELOW_MOV]`` if the subtotal is below the customer's MOV, else ``[]``."""
        ...

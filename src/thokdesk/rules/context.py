"""The inputs ``decide`` judges an order against."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel

from thokdesk.domain import Customer, CustomerHistory, LedgerSummary, StockLevel


class DecisionContext(BaseModel):
    """Everything ``decide`` needs to know about the shop on the decision day.

    ``stock`` is keyed by SKU id; a SKU missing from it counts as out of stock.
    """

    customer: Customer
    ledger: LedgerSummary
    stock: dict[str, StockLevel]
    history: CustomerHistory
    today: date

"""The inputs ``decide`` judges an order against."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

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

    owner_credit_override: bool = False
    """The owner has lifted this order's credit hold. Pass it only from a recorded owner
    decision. The credit-limit and overdue rules are still checked and explained, but they no
    longer hold the order, and the decision carries ``OWNER_CREDIT_OVERRIDE`` instead of their
    codes. Sender, matching, quantity, stock and MOV rules are unaffected."""

    readings: dict[str, str] = Field(default_factory=dict)
    """Whole-message readings of the order's message, keyed by reading name (for a voice note,
    the ``thokdesk.intake`` ``alt_texts`` keys ``stt_primary`` and ``stt_crosscheck``), in the
    order to offer them. Used only when the order itself carries ``ASR_DISAGREEMENT`` or
    ``OCR_LOW_CONFIDENCE``: each distinct reading becomes an option of the question."""

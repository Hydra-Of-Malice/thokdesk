"""Customers (shops), their credit ledger and their purchase history."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer

from thokdesk.domain.enums import CustomerTier, Language, SenderTier


class Customer(BaseModel):
    customer_id: str
    shop_name: str
    contact_name: str | None = None
    wa_id: str  # WhatsApp id (phone in E.164 without '+', or Meta business-scoped id)
    area: str
    tier: CustomerTier = CustomerTier.RETAILER
    preferred_language: Language = Language.HINGLISH
    price_list_id: str
    credit_limit_paise: int
    credit_days: int
    sender_tier: SenderTier = SenderTier.KNOWN
    buyer_item_codes: dict[str, str] = Field(default_factory=dict)  # buyer's code -> sku_id
    gst_state_code: str = "07"  # 07 = Delhi; others mean an inter-state (IGST) sale
    gstin: str | None = None  # 15-character GSTIN of a registered shop; None = unregistered

    @model_serializer(mode="wrap")
    def _omit_missing_gstin(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # A shop without a GSTIN serialises exactly as before the field existed, so the
        # world hash that the frozen eval datasets are pinned to does not change.
        data = handler(self)
        if self.gstin is None:
            data.pop("gstin", None)
        return data


class Invoice(BaseModel):
    invoice_id: str
    customer_id: str
    issued_on: date
    due_on: date
    amount_paise: int
    paid_paise: int = 0

    @property
    def outstanding_paise(self) -> int:
        return max(0, self.amount_paise - self.paid_paise)

    def days_overdue(self, today: date) -> int:
        return max(0, (today - self.due_on).days) if self.outstanding_paise else 0


class LedgerSummary(BaseModel):
    """A customer's credit position on a given day."""

    customer_id: str
    as_of: date
    outstanding_paise: int
    overdue_paise: int
    oldest_overdue_days: int
    open_invoices: list[Invoice] = Field(default_factory=list)


class PurchaseHistoryItem(BaseModel):
    sku_id: str
    times_ordered: int
    median_qty_pieces: int
    max_qty_pieces: int
    last_ordered_on: date


class CustomerHistory(BaseModel):
    """What a shop usually buys. Used for matching priors and quantity-anomaly checks."""

    customer_id: str
    items: dict[str, PurchaseHistoryItem] = Field(default_factory=dict)  # keyed by sku_id
    # Shop-specific slang learned from past confirmed orders: phrase -> sku_id
    learned_aliases: dict[str, str] = Field(default_factory=dict)

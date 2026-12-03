"""The ``World``: all reference data the agent decides against, loaded from ``data/seed``."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from thokdesk.domain.catalogue import Catalogue, StockLevel
from thokdesk.domain.customers import Customer, CustomerHistory, Invoice
from thokdesk.domain.pricing import PriceBook


class World(BaseModel):
    distributor_name: str
    today: date  # the business date the seed data is anchored to
    catalogue: Catalogue
    customers: list[Customer]
    price_book: PriceBook
    stock: list[StockLevel]
    invoices: list[Invoice] = Field(default_factory=list)
    histories: list[CustomerHistory] = Field(default_factory=list)

    def customer_by_wa_id(self, wa_id: str) -> Customer | None:
        return next((c for c in self.customers if c.wa_id == wa_id), None)

    def customer(self, customer_id: str) -> Customer:
        return next(c for c in self.customers if c.customer_id == customer_id)

    def history(self, customer_id: str) -> CustomerHistory:
        found = next((h for h in self.histories if h.customer_id == customer_id), None)
        return found or CustomerHistory(customer_id=customer_id)

"""``generate_world``: assemble the deterministic synthetic Delhi distributor."""

from __future__ import annotations

import random
from datetime import date

from thokdesk.data.activity import build_histories, build_invoices, build_stock
from thokdesk.data.catalogue import build_catalogue, sku_specs
from thokdesk.data.customers import CUSTOMER_SPECS, build_customers
from thokdesk.data.pricing import build_price_book
from thokdesk.domain import World

TODAY = date(2026, 12, 7)
DISTRIBUTOR_NAME = "Lakshmi FMCG Distributors, Delhi (synthetic demo)"


def generate_world(seed: int = 7) -> World:
    """Build the synthetic world. The same ``seed`` always yields an identical ``World``.

    The catalogue and customer list are hand-specified; the seed drives margins, slab coverage,
    stock levels, invoice amounts and purchase histories.
    """
    catalogue = build_catalogue()
    pricing_rng = random.Random(f"{seed}:pricing")
    stock_rng = random.Random(f"{seed}:stock")
    history_rng = random.Random(f"{seed}:history")
    ledger_rng = random.Random(f"{seed}:ledger")
    return World(
        distributor_name=DISTRIBUTOR_NAME,
        today=TODAY,
        catalogue=catalogue,
        customers=build_customers(),
        price_book=build_price_book(sku_specs(), pricing_rng),
        stock=build_stock(catalogue, stock_rng),
        invoices=build_invoices(CUSTOMER_SPECS, ledger_rng, TODAY),
        histories=build_histories(CUSTOMER_SPECS, catalogue, history_rng, TODAY),
    )

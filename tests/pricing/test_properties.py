"""Property-style tests: random price books and asks, checked against independent invariants.

Seeded, so failures reproduce. The floor is recomputed here from the cost row rather than taken
from the engine.
"""

from __future__ import annotations

import random
from datetime import date

import pytest

from tests.pricing.synthetic import SECRET, FakeClock, make_customer
from thokdesk.domain import (
    Catalogue,
    CustomerPriceOverride,
    MinimumOrderQty,
    PriceAsk,
    PriceBand,
    PriceBook,
    PriceList,
    PriceListEntry,
    PricingPolicy,
    QuantitySlab,
    Sku,
    SkuCost,
    UnitKind,
)
from thokdesk.pricing import FloorViolationError, PriceEngine, PricingError

SKU_ID = "RAND-SKU"
BOOKS = 200
ASKS_PER_BOOK = 30


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def _random_world(rng: random.Random) -> tuple[PriceBook, Catalogue, int, int]:
    """A one-SKU world; returns (book, catalogue, landed cost per case, margin bp)."""
    per_case = rng.choice([6, 12, 24, 48])
    list_price = rng.randint(2000, 60000)
    mrp = list_price * rng.randint(90, 140) // (100 * per_case) + 1  # sometimes below list
    landed = list_price * rng.randint(75, 100) // 100  # floor may top the slab: a book error
    margin_bp = rng.randint(0, 500)
    slabs, price, threshold = [], list_price, 0
    for _ in range(rng.randint(0, 3)):
        threshold += rng.randint(2, 40)
        price -= price * rng.randint(0, 300) // 10000
        slabs.append(
            QuantitySlab(sku_id=SKU_ID, unit=UnitKind.CASE, min_qty=threshold, price_paise=price)
        )
    overrides = []
    if rng.random() < 0.3:
        overrides.append(
            CustomerPriceOverride(
                customer_id="C-SHARMA",
                sku_id=SKU_ID,
                unit=UnitKind.CASE,
                price_paise=list_price * rng.randint(85, 105) // 100,
                valid_until=rng.choice([None, date(2026, 11, 1), date(2027, 1, 1)]),
            )
        )
    book = PriceBook(
        price_lists=[
            PriceList(
                price_list_id="PL-RETAIL",
                name="random",
                entries=[PriceListEntry(sku_id=SKU_ID, unit=UnitKind.CASE, price_paise=list_price)],
                slabs=slabs,
            )
        ],
        overrides=overrides,
        moqs=[MinimumOrderQty(sku_id=SKU_ID, unit=UnitKind.CASE, min_qty=rng.randint(1, 8))],
        costs=[
            SkuCost(
                sku_id=SKU_ID,
                unit=UnitKind.CASE,
                landed_cost_paise=landed,
                min_margin_bp=margin_bp,
            )
        ],
        policy=PricingPolicy(
            agent_band_bp=rng.randint(0, 300),
            agent_conditions=rng.choice([[], ["upi_on_delivery"]]),
            max_negotiation_rounds=rng.randint(1, 4),
        ),
    )
    sku = Sku(
        sku_id=SKU_ID,
        name="Random item",
        brand="Demo",
        category="fmcg",
        pack_size="1 pc",
        mrp_paise=mrp,
        pieces_per_case=per_case,
        hsn="0000",
        gst_bp=1800,
    )
    return book, Catalogue(skus=[sku]), landed, margin_bp


@pytest.mark.parametrize("seed", range(4))
def test_no_offer_below_floor_or_above_mrp(seed: int) -> None:
    rng = random.Random(20261207 + seed)
    customer = make_customer()
    for _ in range(BOOKS // 4):
        book, catalogue, landed, margin_bp = _random_world(rng)
        engine = PriceEngine(book, catalogue, offer_secret=SECRET, now=FakeClock())
        per_case = catalogue.skus[0].pieces_per_case
        for _ in range(ASKS_PER_BOOK):
            unit = rng.choice([UnitKind.CASE, UnitKind.PIECE])
            per_unit = per_case if unit is UnitKind.CASE else 1
            floor = _ceil_div(landed * per_unit * (10000 + margin_bp), per_case * 10000)
            cap = engine.mrp_cap_paise(SKU_ID, unit)
            qty = rng.randint(1, 200) * (per_case if unit is UnitKind.PIECE else 1)
            quote = engine.quote_line(customer, SKU_ID, unit, qty)
            assert quote.unit_price_paise <= cap
            assert quote.line_total_paise == quote.unit_price_paise * qty
            if rng.random() < 0.5:  # near the reference, where the AGENT and OWNER bands live
                asked = quote.unit_price_paise * rng.randint(9500, 10050) // 10000
            else:
                asked = rng.randint(-100, cap * 13 // 10)
            ask = PriceAsk(
                customer_id=customer.customer_id,
                sku_id=SKU_ID,
                unit=unit,
                qty=qty,
                asked_unit_price_paise=asked,
                raw_text="",
                round=rng.randint(1, 4),
            )

            outcome = engine.evaluate_ask(ask, customer)
            if asked < floor or asked > cap:
                assert outcome.band is PriceBand.REJECT
            if outcome.band is PriceBand.AUTO:
                assert asked >= outcome.reference_price_paise
            if outcome.counter_offer is not None:
                price = outcome.counter_offer.unit_price_paise
                assert floor <= price <= cap
                assert price <= outcome.reference_price_paise
                assert outcome.counter_offer.issued_by == "engine"
                assert engine.verify_offer(outcome.counter_offer)
            if outcome.owner_recommendation_paise is not None:
                assert floor <= outcome.owner_recommendation_paise <= cap
                assert outcome.needs_owner

            approved = rng.randint(1, cap * 11 // 10)
            override = rng.random() < 0.5
            if approved > cap:
                with pytest.raises(PricingError):
                    engine.owner_approve(outcome, approved, override_floor=True)
            elif approved < floor and not override:
                with pytest.raises(FloorViolationError):
                    engine.owner_approve(outcome, approved)
            else:
                offer = engine.owner_approve(outcome, approved, override_floor=override)
                assert offer.issued_by == "owner" and engine.verify_offer(offer)

"""quote_line, check_mov and mrp_cap_paise."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.pricing.synthetic import (
    BISCUIT,
    CHIPS,
    NOODLES,
    SOAP,
    UNLISTED,
    FakeClock,
    make_customer,
)
from thokdesk.domain import Customer, CustomerTier, PriceBasis, ReasonCode, UnitKind
from thokdesk.pricing import PriceEngine, PricingError

CASE = UnitKind.CASE


@pytest.mark.parametrize(
    ("qty", "price", "basis"),
    [
        (5, 13000, PriceBasis.LIST_PRICE),
        (24, 13000, PriceBasis.LIST_PRICE),
        (25, 12850, PriceBasis.SLAB_PRICE),
        (49, 12850, PriceBasis.SLAB_PRICE),
        (50, 12750, PriceBasis.SLAB_PRICE),
        (99, 12750, PriceBasis.SLAB_PRICE),
        (100, 12650, PriceBasis.SLAB_PRICE),
        (500, 12650, PriceBasis.SLAB_PRICE),
    ],
)
def test_best_reached_slab_beats_list_price(
    engine: PriceEngine, sharma: Customer, qty: int, price: int, basis: PriceBasis
) -> None:
    quote = engine.quote_line(sharma, BISCUIT, CASE, qty)
    assert quote.unit_price_paise == price
    assert quote.basis is basis
    assert quote.reason_codes == [ReasonCode(basis.value)]
    assert quote.line_total_paise == price * qty


@pytest.mark.parametrize(("qty", "next_min_qty"), [(10, 25), (25, 50), (49, 50), (50, 100)])
def test_next_slab_hint_points_to_the_next_cheaper_slab(
    engine: PriceEngine, sharma: Customer, qty: int, next_min_qty: int
) -> None:
    quote = engine.quote_line(sharma, BISCUIT, CASE, qty)
    assert quote.next_slab is not None
    assert quote.next_slab.min_qty == next_min_qty
    assert quote.next_slab.price_paise < quote.unit_price_paise


def test_top_slab_has_no_next_slab(engine: PriceEngine, sharma: Customer) -> None:
    assert engine.quote_line(sharma, BISCUIT, CASE, 100).next_slab is None


def test_valid_customer_override_beats_the_best_slab(engine: PriceEngine, gupta: Customer) -> None:
    quote = engine.quote_line(gupta, BISCUIT, CASE, 100)
    assert quote.unit_price_paise == 12700  # override wins on priority, even above the slab
    assert quote.basis is PriceBasis.CUSTOMER_PRICE
    assert quote.reason_codes == [ReasonCode.CUSTOMER_PRICE]
    assert quote.next_slab is None


def test_expired_override_is_ignored(engine: PriceEngine, verma: Customer) -> None:
    quote = engine.quote_line(verma, BISCUIT, CASE, 100)
    assert quote.unit_price_paise == 12650
    assert quote.basis is PriceBasis.SLAB_PRICE


@pytest.mark.parametrize(
    ("utc_moment", "price"),
    [
        (datetime(2026, 12, 31, 10, 0, tzinfo=UTC), 12700),  # 15:30 IST on 31 Dec: still valid
        (datetime(2026, 12, 31, 19, 0, tzinfo=UTC), 12650),  # 00:30 IST on 1 Jan: expired
    ],
)
def test_override_validity_uses_the_delhi_business_date(
    clock: FakeClock, engine: PriceEngine, gupta: Customer, utc_moment: datetime, price: int
) -> None:
    clock.current = utc_moment
    assert engine.quote_line(gupta, BISCUIT, CASE, 100).unit_price_paise == price


def test_below_moq_gets_list_price_even_with_an_override(
    engine: PriceEngine, gupta: Customer
) -> None:
    quote = engine.quote_line(gupta, BISCUIT, CASE, 4)
    assert quote.unit_price_paise == 13000
    assert quote.basis is PriceBasis.LIST_PRICE
    assert quote.reason_codes == [ReasonCode.LIST_PRICE, ReasonCode.BELOW_MOQ_STANDARD_RATE]
    assert quote.next_slab is not None and quote.next_slab.min_qty == 25


@pytest.mark.parametrize(("pieces", "below_moq"), [(59, True), (60, False)])
def test_moq_is_compared_in_pieces(
    engine: PriceEngine, sharma: Customer, pieces: int, below_moq: bool
) -> None:
    quote = engine.quote_line(sharma, BISCUIT, UnitKind.PIECE, pieces)
    assert quote.unit_price_paise == 1083  # ₹130 / 12, half-up to the paisa
    assert (ReasonCode.BELOW_MOQ_STANDARD_RATE in quote.reason_codes) is below_moq


def test_case_price_converts_to_inner(engine: PriceEngine, sharma: Customer) -> None:
    quote = engine.quote_line(sharma, SOAP, UnitKind.INNER, 3)
    assert quote.unit_price_paise == 12500  # ₹1,500 per 48 pieces -> ₹125 per inner of 4
    assert quote.next_slab is not None and quote.next_slab.min_qty == 10


def test_slab_reached_through_a_smaller_unit(engine: PriceEngine, sharma: Customer) -> None:
    quote = engine.quote_line(sharma, SOAP, UnitKind.INNER, 120)  # 480 pieces = 10 cases
    assert quote.basis is PriceBasis.SLAB_PRICE
    assert quote.unit_price_paise == 12083  # ₹1,450 x 4 / 48


def test_price_above_mrp_is_capped_and_flagged(engine: PriceEngine, sharma: Customer) -> None:
    quote = engine.quote_line(sharma, CHIPS, CASE, 10)
    assert quote.unit_price_paise == 12000 == engine.mrp_cap_paise(CHIPS, CASE)
    assert quote.reason_codes == [ReasonCode.LIST_PRICE, ReasonCode.PRICE_ABOVE_MRP]


@pytest.mark.parametrize(
    ("sku_id", "unit", "cap"),
    [
        (BISCUIT, CASE, 14400),
        (BISCUIT, UnitKind.PIECE, 1200),
        (BISCUIT, UnitKind.DOZEN, 14400),
        (SOAP, UnitKind.INNER, 14000),
        (NOODLES, CASE, 33600),
    ],
)
def test_mrp_cap_is_mrp_times_pieces(
    engine: PriceEngine, sku_id: str, unit: UnitKind, cap: int
) -> None:
    assert engine.mrp_cap_paise(sku_id, unit) == cap


@pytest.mark.parametrize(
    ("customer", "sku_id", "unit", "qty"),
    [
        (make_customer(), "NO-SUCH-SKU", CASE, 1),
        (make_customer(), BISCUIT, CASE, 0),
        (make_customer(), BISCUIT, CASE, -3),
        (make_customer(), BISCUIT, UnitKind.KG, 10),
        (make_customer(), SOAP, UnitKind.STRIP, 1),
        (make_customer(), UNLISTED, CASE, 10),
        (make_customer(price_list_id="PL-NOPE"), BISCUIT, CASE, 10),
    ],
)
def test_quote_refuses_what_it_cannot_price(
    engine: PriceEngine, customer: Customer, sku_id: str, unit: UnitKind, qty: int
) -> None:
    with pytest.raises(PricingError):
        engine.quote_line(customer, sku_id, unit, qty)


def test_mrp_cap_refuses_uncountable_units(engine: PriceEngine) -> None:
    with pytest.raises(PricingError):
        engine.mrp_cap_paise(BISCUIT, UnitKind.LITRE)


@pytest.mark.parametrize(
    ("tier", "subtotal", "expected"),
    [
        (CustomerTier.RETAILER, 299999, [ReasonCode.BELOW_MOV]),
        (CustomerTier.RETAILER, 300000, []),
        (CustomerTier.WHOLESALER, 999999, [ReasonCode.BELOW_MOV]),
        (CustomerTier.WHOLESALER, 1000000, []),
        (CustomerTier.MODERN_TRADE, 499999, [ReasonCode.BELOW_MOV]),
    ],
)
def test_check_mov_by_tier(
    engine: PriceEngine, tier: CustomerTier, subtotal: int, expected: list[ReasonCode]
) -> None:
    assert engine.check_mov(make_customer(tier=tier), subtotal) == expected
